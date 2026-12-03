import io
import json
import statistics
import threading
import time
import uuid
from collections import defaultdict
from datetime import datetime, timezone

import paho.mqtt.client as mqtt
from minio import Minio

# ---------- Configuration ----------
MQTT_HOST, MQTT_PORT = "localhost", 1883
MQTT_TOPIC = "iot/#"

MINIO_ENDPOINT = "localhost:9000"
MINIO_ACCESS_KEY = "admin"
MINIO_SECRET_KEY = "admin12345"
BUCKET = "iot-datalake"

BATCH_SIZE = 500          # flush dès qu'on a 500 messages…
FLUSH_INTERVAL = 30       # …ou toutes les 30 secondes
METRICS_INTERVAL = 60     # envoi des métriques vers MinIO toutes les 60 s

# ---------- État partagé ----------
buffers = defaultdict(list)   # clé = chemin de partition, valeur = liste de lignes JSON
buffer_count = 0
latencies = []                # latences (ms) des messages depuis le dernier flush
metrics_buffer = []           # métriques en attente d'envoi
lock = threading.Lock()
stats = {"received": 0, "written": 0, "errors": 0}

minio_client = Minio(MINIO_ENDPOINT, access_key=MINIO_ACCESS_KEY,
                     secret_key=MINIO_SECRET_KEY, secure=False)


def partition_path(ts: datetime) -> str:
    return f"raw/iot/year={ts:%Y}/month={ts:%m}/day={ts:%d}/hour={ts:%H}"


def upload(object_name: str, lines: list[str]) -> int:
    data = ("\n".join(lines) + "\n").encode("utf-8")
    minio_client.put_object(
        BUCKET, object_name, io.BytesIO(data), length=len(data),
        content_type="application/x-ndjson",
    )
    return len(data)


def percentile(values, p):
    if not values:
        return None
    if len(values) == 1:
        return round(values[0], 1)
    return round(statistics.quantiles(values, n=100)[p - 1], 1)


last_flush_time = time.time()


def flush():
    """Écrit les buffers dans MinIO et enregistre une métrique.
    Appelée UNIQUEMENT depuis le thread principal."""
    global buffer_count, latencies, last_flush_time
    with lock:
        to_write = dict(buffers)
        buffers.clear()
        buffer_count = 0
        lat = latencies
        latencies = []

    if not to_write:
        return

    t0 = time.perf_counter()
    now = datetime.now(timezone.utc)
    n_msgs = n_files = n_bytes = 0
    for partition, lines in to_write.items():
        name = f"{partition}/batch_{now:%Y%m%dT%H%M%S}_{uuid.uuid4().hex[:6]}.jsonl"
        try:
            n_bytes += upload(name, lines)
            n_msgs += len(lines)
            n_files += 1
            stats["written"] += len(lines)
            print(f"✔ {len(lines):>4} msgs → {name}")
        except Exception as e:
            print(f"✘ Échec upload {name}: {e} — remise en buffer")
            with lock:
                buffers[partition].extend(lines)
                buffer_count += len(lines)

    elapsed = time.time() - last_flush_time
    last_flush_time = time.time()
    with lock:
        pending = buffer_count

    metrics_buffer.append({
        "ts": now.isoformat(timespec="milliseconds"),
        "messages": n_msgs,
        "files": n_files,
        "bytes": n_bytes,
        "flush_ms": round((time.perf_counter() - t0) * 1000, 1),
        "throughput_msg_s": round(n_msgs / elapsed, 1) if elapsed > 0 else None,
        "latency_p50_ms": percentile(lat, 50),
        "latency_p95_ms": percentile(lat, 95),
        "received_total": stats["received"],
        "written_total": stats["written"],
        "errors_total": stats["errors"],
        "buffer_after": pending,
    })


def flush_metrics():
    """Envoie les métriques accumulées dans monitoring/ (un fichier par minute)."""
    global metrics_buffer
    if not metrics_buffer:
        return
    batch, metrics_buffer = metrics_buffer, []
    now = datetime.now(timezone.utc)
    name = (f"monitoring/ingestion/date={now:%Y-%m-%d}/"
            f"metrics_{now:%Y%m%dT%H%M%S}.jsonl")
    try:
        upload(name, [json.dumps(m) for m in batch])
        print(f"📊 {len(batch)} métriques → {name}")
    except Exception as e:
        print(f"✘ Échec métriques: {e}")
        metrics_buffer = batch + metrics_buffer


# ---------- Callbacks MQTT (thread réseau : doivent être rapides) ----------
def on_connect(client, userdata, flags, reason_code, properties):
    print(f"Connecté à MQTT ({reason_code}) — abonnement à {MQTT_TOPIC}")
    client.subscribe(MQTT_TOPIC, qos=1)


def on_message(client, userdata, msg):
    global buffer_count
    stats["received"] += 1
    received_at = datetime.now(timezone.utc)
    raw = msg.payload.decode("utf-8", errors="replace")
    latency = None

    try:
        record = json.loads(raw)
        event_time = datetime.fromisoformat(record["timestamp"])
        record["_topic"] = msg.topic
        record["_ingested_at"] = received_at.isoformat(timespec="milliseconds")
        partition = partition_path(event_time)
        line = json.dumps(record)
        latency = (received_at - event_time).total_seconds() * 1000
    except (json.JSONDecodeError, KeyError, ValueError) as e:
        stats["errors"] += 1
        partition = f"raw/_errors/day={received_at:%Y-%m-%d}"
        line = json.dumps({"topic": msg.topic, "payload": raw, "error": str(e),
                           "_ingested_at": received_at.isoformat()})

    with lock:
        buffers[partition].append(line)
        buffer_count += 1
        if latency is not None:
            latencies.append(latency)
    # Pas de flush ici : le thread réseau ne fait que recevoir.


def main():
    if not minio_client.bucket_exists(BUCKET):
        minio_client.make_bucket(BUCKET)
        print(f"Bucket {BUCKET} créé")

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id="iot-ingestion", clean_session=False)
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(MQTT_HOST, MQTT_PORT, keepalive=60)
    client.loop_start()

    last_flush = last_stats = last_metrics = time.time()
    last_printed = None
    try:
        while True:
            time.sleep(0.2)
            with lock:
                full = buffer_count >= BATCH_SIZE
            if full or time.time() - last_flush >= FLUSH_INTERVAL:
                flush()
                last_flush = time.time()
            if time.time() - last_metrics >= METRICS_INTERVAL:
                flush_metrics()
                last_metrics = time.time()
            if time.time() - last_stats >= FLUSH_INTERVAL:
                if stats != last_printed:
                    print(f"   stats: {stats}")
                    last_printed = dict(stats)
                last_stats = time.time()
    except KeyboardInterrupt:
        print("\nArrêt — écriture du dernier lot…")
    finally:
        client.loop_stop()
        flush()
        flush_metrics()
        client.disconnect()
        print(f"Final: {stats}")


if __name__ == "__main__":
    main()