# OhLibre

OhLibre télécharge les épisodes publics d'OHdio dans une bibliothèque locale.
Il ne fournit pas de serveur de balados. [Audiobookshelf](https://github.com/advplyr/audiobookshelf)
offre un bon serveur de balados pour accéder à cette bibliothèque.

## Avec Docker Compose

Dans [`docker-compose.yml`](docker-compose.yml), modifie `volumes.source`
pour choisir le dossier de ta bibliothèque et `OHDIO_SHOWS` pour choisir
les numéros d'émissions. Le Compose utilise `oturcot/ohlibre:latest`.

```sh
docker compose up -d
docker compose logs -f ohdio
```

Les journaux indiquent le nom de l'émission. Pour un balado sans horaire connu,
ce nom peut être inconnu jusqu'à la première récupération d'épisodes.

Le dossier par défaut est `./podcasts`. Conserve son sous-dossier caché
`.ohdio` : il permet la déduplication et la reprise.
Si un épisode complet indexé est introuvable, OhLibre signale l'erreur sans
le retélécharger. Vérifie le montage de la bibliothèque ou restaure le fichier
à son emplacement d'origine ; les vérifications reprendront lorsqu'il sera
de nouveau accessible.
À chaque consultation d'une émission, le dernier épisode disponible est aussi
vérifié, quel que soit son âge : fichier, titre et description.

Après la publication, OhLibre vérifie les changements de titre et de description
pendant sept jours : toutes les 5 minutes durant la première heure, puis toutes
les 15 minutes jusqu'à 6 heures, 30 minutes jusqu'à 24 heures, une heure jusqu'à
48 heures et enfin toutes les 24 heures.

Pour un épisode publié en plusieurs segments, le chemin du premier fichier
reste inchangé lors des corrections de titre et de l'ajout des segments. Le
titre et la description restent à jour dans les métadonnées audio, même si le
nom du fichier conserve le titre initial.

## Avec Docker

Remplace le chemin hôte par le chemin de ta bibliothèque :

```sh
docker run -d --name ohlibre --restart unless-stopped \
  -e OHDIO_SHOWS=6056,12879,3858,302,3855,52 \
  -e OHDIO_OUTPUT=/podcasts \
  --mount type=bind,source=/chemin/vers/podcasts,target=/podcasts \
  oturcot/ohlibre:latest
docker logs -f ohlibre
```

Crée le dossier hôte avant la commande. `latest` correspond à la dernière
version stable; utilise `beta` pour la dernière version de `main`.
Ne lance pas deux conteneurs sur la même bibliothèque.

Les notes de chaque release indiquent l'image Docker, les versions de Debian
et de Python relevées dans les images testées, ainsi que les changements.

## Sécurité CI

La CI construit et exécute les images des PR autorisées sur un runner
auto-hébergé. Dans les paramètres GitHub Actions du dépôt, exige l'approbation
explicite des workflows proposés par les contributeurs externes; approuve le
commit courant de la PR, et non une version antérieure. Protège `main` et
`stable` avec le statut requis `CI / gated tests` : le workflow ne peut pas
protéger lui-même le runner contre une modification proposée par une PR.

Les mises à jour Dependabot fusionnées et testées sur `main` sont proposées
automatiquement à `stable` par une PR distincte, qui doit aussi passer la CI
avant sa fusion et la release.
