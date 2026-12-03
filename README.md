# Data Lake IoT

Pipeline de données IoT de bout en bout : des capteurs simulés publient leurs mesures en MQTT, un service d'ingestion les range dans un data lake compatible S3 (MinIO), puis des traitements Python produisent des données propres et des indicateurs exploités par un tableau de bord.

Projet académique réalisé dans le cadre du cycle ingénieur Ingénierie des Données (ENSA Al Hoceima).

![Tableau de bord](docs/images/dashboard_overview.png)

## Points clés

| Indicateur | Valeur |
|---|---|
| Volume traité | ~89 000 mesures, 20 capteurs, 5 sites, 4 jours |
| Perte de messages | 0 % (après correction d'une perte initiale de 51 %) |
| Latence d'ingestion (p95) | 27 ms, de la mesure au stockage |
| Stockage Parquet vs JSON | 8,3 fois plus compact (23,9 Mo → 2,9 Mo) |
| Vitesse de lecture Parquet vs JSON | 27 à 32 fois plus rapide |
| Contrôle qualité | Quality gate automatique avant publication |

## Architecture

```mermaid
flowchart LR
    S[Simulateur de capteurs<br/>Python] -->|MQTT QoS 1| B[Broker<br/>Mosquitto]
    B --> I[Service d'ingestion<br/>Python]
    I -->|JSON Lines<br/>par lots| R
    subgraph L[Data lake MinIO]
        R[raw/] --> P[processed/<br/>Parquet]
        P --> C[curated/<br/>agrégats]
        Q[quality/]
        M[monitoring/]
    end
    I -.métriques.-> M
    N[Notebooks<br/>traitement] --> P
    N -.rapports.-> Q
    C --> D[Tableau de bord<br/>Streamlit]
    Q --> D
    M --> D
```

Le data lake suit une architecture en zones (medallion) :

| Zone | Contenu | Format | Partitionnement |
|---|---|---|---|
| `raw/` | Messages tels que reçus, jamais modifiés | JSON Lines | `year/month/day/hour` (heure de mesure) |
| `raw/_errors/` | Messages invalides mis de côté (dead letter) | JSON Lines | `day` |
| `processed/` | Données dédoublonnées, typées, valeurs aberrantes neutralisées | Parquet | `date/site` |
| `curated/` | Agrégats horaires par capteur, journaliers par site | Parquet | aucun |
| `quality/` | Rapports de contrôle qualité de chaque exécution | JSON | `date` |
| `monitoring/` | Métriques d'ingestion, de traitement et de performance | JSON / JSON Lines | `date` |

## Stack technique

- **Python 3** : simulation, ingestion, traitement (pandas, pyarrow), tableau de bord
- **MQTT / Eclipse Mosquitto** : transport des messages capteurs
- **MinIO** : stockage objet compatible S3
- **Apache Parquet** : format colonne pour les zones processed et curated
- **Streamlit, Plotly** : tableau de bord
- **Docker Compose** : infrastructure locale

## Fonctionnalités

**Simulation réaliste.** Nombre de capteurs configurable, cycle jour/nuit sur la température et l'humidité, hausse du CO₂ aux heures de bureau, décharge des batteries, pannes aléatoires de 1 à 10 minutes, valeurs manquantes (5 %) et aberrantes (2 %) injectées volontairement. Un mode historique génère plusieurs jours de données en quelques minutes.

**Ingestion fiable.** Abonnement MQTT en QoS 1 avec session persistante, mise en lots (500 messages ou 30 secondes) pour éviter la multiplication de petits fichiers, partitionnement selon l'heure de mesure et non de réception, file d'erreurs pour les messages invalides, remise en file en cas d'échec d'écriture.

**Qualité des données.** Audit des valeurs manquantes,