# Robot Yeu

Surveille les traversées **Yeu → Fromentine du dimanche 3 janvier 2027 (09h00 et 14h30)**
sur https://resa3.yeu-continent.fr/ et envoie une notification ntfy dès qu'une place se libère.

- Vérification toutes les minutes, en continu, via GitHub Actions.
- Le canal ntfy est stocké dans le secret `NTFY_TOPIC` du dépôt.
- Tester : onglet **Actions** → *Robot Yeu* → **Run workflow**.
- Arrêter : onglet **Actions** → *Robot Yeu* → **⋯** → **Disable workflow**.
- Changer les horaires surveillés : ligne `HEURES` dans `robot_yeu.py`.
