import argparse
import json
import math
import random
import time
from datetime import datetime, timedelta, timezone

import paho.mqtt.client as mqtt

SITES = {
    # site: (temp_base, hum_base)
    "salle-a": (22, 45),
    "salle-b": (24, 50),
    "entrepot": (17, 62),
    "laboratoire": (21, 40),
    "serveurs": (19, 35),
}


class Sensor:
    """Un capteur virtuel avec son propre état (batterie, panne)."""

    def __init__(self, idx, site, base_temp, base_hum):
        self.device_id = f"sensor-{idx:03d}"
        self.site = site
        self.base_temp = base_temp + random.uniform(-1, 1)
        self.base_hum = base_hum + random.uniform(-3, 3)
        self.battery = random.uniform(70, 100)
        self.offline_until = None

    def is_online(self, now):
        if self.offline_until and now < self.offline_until:
            return False
        if random.random() < 0.001:  # 0,1 % de chance de tomber en panne
            self.offline_until = now + timedelta(minutes=random.randint(1, 10))
            return False
        return True

    def read(self, now, missing_rate, outlier_rate):
        hour = now.hour + now.minute / 60
        daily = math.sin((hour - 9) / 24 * 2 * math.pi)          # max ~15h, min ~3h
        office = 1 if 8 <= hour <= 18 and now.weekday() < 5 else 0

        temperature = self.base_temp + 3 * daily + random.gauss(0, 0.5)
        humidity = self.base_hum - 5 * daily + random.gauss(0, 2)
        co2 = 450 + 400 * office + random.gauss(0, 50)
        pressure = 1013 + random.gauss(0, 2)
        self.battery = max(0, self.battery - random.uniform(0, 0.01))

        def corrupt(value, outlier):
            r = random.random()
            if r < missing_rate:
                return None
            if r < missing_rate + outlier_rate:
                return outlier
            return value

        return {
            "device_id": self.device_id,
            "site": self.site,
            "timestamp": now.isoformat(timespec="milliseconds"),
            "temperature": corrupt(round(temperature, 2), 999.0),
            "humidity": corrupt(round(humidity, 2), -50.0),
            "co2": corrupt(int(co2), 99999),
            "pressure": corrupt(round(pressure, 1), 0.0),
            "battery": round(self.battery, 1),
        }


def parse_args():
    p = argparse.ArgumentParser(description="Simulateur de capteurs IoT (MQTT)")
    p.add_argument("--host", default="localhost")
    p.add_argument("--port", type=int, default=1883)
    p.add_argument("--devices", type=int, default=20, help="nombre de capteurs")
    p.add_argument("--interval", type=float, default=5, help="secondes entre deux mesures")
    p.add_argument("--missing-rate", type=float, default=0.05)
    p.add_argument("--outlier-rate", type=float, default=0.02)
    p.add_argument("--backfill-days", type=int, default=0,
                   help="génère N jours d'historique le plus vite possible, puis s'arrête")
    p.add_argument("--seed", type=int, default=None, help="pour des résultats reproductibles")
    return p.parse_args()


def build_sensors(n):
    sites = list(SITES.items())
    sensors = []
    for i in range(1, n + 1):
        site, (t, h) = sites[(i - 1) % len(sites)]
        sensors.append(Sensor(i, site, t, h))
    return sensors


def publish_round(client, sensors, now, args):
    """Publie une mesure par capteur en ligne. Renvoie (nb envoyés, dernier message)."""
    sent, last_info = 0, None
    for s in sensors:
        if not s.is_online(now):
            continue
        reading = s.read(now, args.missing_rate, args.outlier_rate)
        last_info = client.publish(f"iot/{s.site}/{s.device_id}", json.dumps(reading), qos=1)
        sent += 1
    return sent, last_info


def main():
    args = parse_args()
    if args.seed is not None:
        random.seed(args.seed)

    sensors = build_sensors(args.devices)
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="iot-simulator")
    client.connect(args.host, args.port, keepalive=60)
    client.loop_start()

    total = 0
    try:
        if args.backfill_days > 0:
            # Mode historique : horloge simulée, au rythme des accusés du broker
            now = datetime.now(timezone.utc) - timedelta(days=args.backfill_days)
            end = datetime.now(timezone.utc)
            print(f"Backfill {args.backfill_days} j, {args.devices} capteurs…")
            next_log = 10000
            while now < end:
                sent, info = publish_round(client, sensors, now, args)
                total += sent
                if info:
                    info.wait_for_publish()   # backpressure : attendre le PUBACK
                if total >= next_log:
                    print(f"  {now:%Y-%m-%d %H:%M}  —  {total} messages")
                    next_log += 10000
                now += timedelta(seconds=args.interval)
        else:
            # Mode temps réel
            print(f"Temps réel : {args.devices} capteurs toutes les {args.interval}s (Ctrl+C pour arrêter)")
            while True:
                now = datetime.now(timezone.utc)
                sent, _ = publish_round(client, sensors, now, args)
                total += sent
                print(f"{now:%H:%M:%S}  {sent} msgs  (total {total})")
                time.sleep(args.interval)
    except KeyboardInterrupt:
        pass
    finally:
        client.loop_stop()
        client.disconnect()
        print(f"\nTerminé — {total} messages publiés.")


if __name__ == "__main__":
    main()