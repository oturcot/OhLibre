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
Si un épisode complet indexé du dernier mois est introuvable et figure encore
sur la page OHdio, OhLibre tente de le retélécharger à son emplacement d'origine.
Les épisodes indexés plus anciens ne sont pas vérifiés ni retéléchargés.
Le dernier épisode disponible du dernier mois est aussi vérifié pour son titre
et sa description.
Si un index déjà chargé disparaît, OhLibre interrompt les téléchargements et
signale une erreur jusqu'à son retour. La présence d'un index ne garantit pas
à elle seule que le NAS est monté ; vérifie le montage avant un premier
démarrage, car un index absent peut aussi correspondre à une installation neuve.
L'index ne conserve que les deux derniers mois de publications complètes.
Les épisodes incomplets et ceux dont le suivi des métadonnées est encore actif
restent indexés jusqu'à la fin de leur traitement. Les fichiers audio ne sont
pas supprimés. Les anciens épisodes ne sont pas retéléchargés après leur
retrait de l'index, mais une rediffusion utilisant uniquement des identifiants
audio plus anciens que cette période ne peut plus être reconnue par l'index.

Après la publication, OhLibre vérifie les changements de titre et de description
pendant sept jours : toutes les 5 minutes durant la première heure, puis toutes
les 15 minutes jusqu'à 6 heures, 30 minutes jusqu'à 24 heures, une heure jusqu'à
48 heures et enfin toutes les 24 heures.

Les épisodes multisegments sont téléchargés seulement quand le nombre de
segments prévu est annoncé et que tous les flux annoncés sont accessibles.
Ils sont assemblés dans l'ordre OHdio, puis publiés d'un seul coup par
remplacement atomique. Il n'y a pas de limite de deux segments : dans
`SCHEDULES` de [`downloader.py`](downloader.py), `parts` indique le nombre
minimal attendu et `last_end` la fin prévue du dernier segment.

Les premières vérifications ont lieu en heure `America/Toronto` :

| Émission | Première vérification |
| --- | --- |
| Moteur de recherche | Lun.–jeu. 20 h |
| Moteur en herbe | Ven. 19 h 30, épisode complet seulement |
| Midi info | Lun.–ven. 13 h |
| À la une | Lun.–ven. 5 h 30 |
| Aujourd'hui l'histoire | Lun.–jeu. 18 h 55 |
| Les années lumière | Dim. 14 h |

OhLibre revérifie toutes les cinq minutes jusqu'à l'épisode complet, une
rediffusion reconnue ou minuit. Au démarrage, il vérifie le dernier créneau
passé sans télécharger l'émission du jour avant sa fin prévue. Les balados
sans horaire connu restent vérifiés au démarrage, puis à 0 h, 6 h, 12 h et 18 h;
tous leurs segments annoncés doivent être accessibles.

Les anciens fichiers partiels et les segments en attente dans `.ohdio` sont
conservés jusqu'à la publication complète au même chemin. Les nouveaux fichiers
utilisent le nom `AAAA-MM-JJ_ID-émission_ID-épisode.mp3` (par exemple
`2026-11-16_302_305.mp3`). Les fichiers existants conservent leur nom. Une
correction de titre ou de description modifie les métadonnées audio sans
renommer le fichier.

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
