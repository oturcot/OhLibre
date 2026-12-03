# OhLibre

- Ce projet récupère les épisodes OHdio accessibles sans authentification. Ne pas contourner les restrictions d'accès.
- Configurer les émissions (`6056`, `12879`, `3858`, `302`, `3855`, `52`) et le chemin hôte dans Docker Compose.
- Garder séparés le fournisseur OHdio, le calendrier en `America/Toronto` et la publication audio avec FFmpeg.
- Vérifier les émissions programmées toutes les cinq minutes à partir de la fin prévue du dernier segment, jusqu'à l'épisode complet, une rediffusion reconnue ou minuit; pour les balados sans horaire, vérifier quatre fois par jour.
- Attendre le nombre de segments prévu et l'accès à tous les flux annoncés avant de télécharger; publier uniquement l'épisode complet, assemblé atomiquement dans l'ordre de diffusion, sans limite de deux segments. Conserver les anciens fichiers partiels jusqu'à leur remplacement complet au même chemin. Persister les identifiants des épisodes et segments; ignorer les rediffusions détectables.
- Tester les six émissions et les images amd64 et arm64 sur les PR autorisées, sur `main` et avant les releases. Tous les jobs utilisent le runner auto-hébergé Linux x64 avec les labels `self-hosted`, `Linux` et `X64`. Docker Engine, Docker Compose et FFmpeg (dont ffprobe) doivent être accessibles au compte du runner; les PR externes exigent l'approbation du commit courant. Après fusion, réutiliser les images testées uniquement si l'arbre Git correspond exactement; retester les mêmes archives avant publication et reconstruire si aucune archive correspondante n'est disponible.
- Conserver les archives testées sept jours dans `RUNNER_WORKSPACE/.ohlibre-image-archives` et comme artefacts GitHub; le stockage du runner doit être partagé entre les jobs, et le runner doit disposer de `flock` et `sha256sum`.
- Publier les images testées sur Docker Hub public avec `DOCKERHUB_USERNAME` et `DOCKERHUB_TOKEN`. Ne pas joindre les archives d'images aux releases GitHub; conserver le Compose et sa somme de contrôle.
- Ne pas ajouter de serveur ou de fonctionnalité hors périmètre sans approbation. Vérifier le contrat OHdio sur les pages publiques et garder les tests déterministes indépendants du réseau.
