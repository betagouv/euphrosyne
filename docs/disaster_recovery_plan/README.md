# Plan de reprise d'activité — Plateforme Euphrosyne

Version du 30/11/2026. Ce document dit quoi faire pour restaurer les données de la Plateforme Euphrosyne après un sinistre : base de données, fichiers scientifiques, index de recherche, données Guacamole.

## 1. Réflexes en cas d'incident

1. **Noter l'heure** à laquelle le problème est apparu (ou la dernière heure où tout était normal).
2. **Ne rien supprimer ni écraser.** Restaurer à côté, comparer, puis seulement remplacer.
3. **Prévenir** les responsables de la Plateforme et les utilisateurs concernés.
4. **Agir vite** : certains points de restauration ne sont conservés que quelques jours (sauvegardes quotidiennes de la base, blobs COOL, MySQL ; voir tableau). Passé ce délai, ils disparaissent. La fenêtre exacte se lit dans Scalingo ou le portail Azure.
5. Identifier le composant touché et suivre sa procédure (§3). En cas de perte de plusieurs composants, suivre l'ordre du §4.

**Objectif :** reprise et perte de données de moins d'une semaine au maximum.

## 2. Ce qui est sauvegardé

| Composant | Sauvegarde | Conservation | Perte maximale | Durée de restauration |
| --- | --- | --- | --- | --- |
| Base PostgreSQL (`euphrosyne-production`, Scalingo, région `osc-secnum-fr1`) | Sauvegarde Scalingo quotidienne à 22:00 UTC, plus une hebdomadaire le dimanche | Quelques jours de quotidiennes, plusieurs semaines d'hebdomadaires | 24 h | Quelques minutes (base de petite taille) |
| Fichiers HOT (Azure Fileshare `euphro-prod-guacd-filestransfer`, compte `euphroprodsa`) | Azure Backup, coffre `Euphrosyne-backup-vault`, un point par jour à 04:30 UTC | Plusieurs semaines de points quotidiens, puis quelques points hebdomadaires | 24 h | 1,27 Go en moins de 2 minutes ; **≈ 21 h estimées** pour le partage entier (≈ 1 To), non mesurées |
| Fichiers COOL (stockage Blob, compte `euphroprodsa`) | Versions des blobs, suppression réversible, restauration à un instant donné | Suppression réversible et restauration à un instant donné : quelques jours | Selon le moment de détection | Blob : quelques secondes ; conteneur : moins d'une minute ; restauration à un instant donné : environ 1 h |
| Index de recherche Elasticsearch (Catalogue de données) | Aucune : l'index est reconstruit depuis la base | — | Celle de la base | Quelques secondes à quelques minutes |
| Données Guacamole (MySQL `euphro-prod-guacamole-sql-server`) | Sauvegardes automatiques Azure | Quelques jours | Instant au choix dans la fenêtre de conservation | Environ 7 minutes (mesuré lors d'un test) |

Les durées sont des mesures sur des volumes de test, sauf l'estimation pour le partage HOT entier.

## 3. Procédures

### Prérequis communs

- Accès à l'application Scalingo de production et au groupe de ressources Azure `Euphrosyne` (CLI `scalingo` et `az` connectées).

### S1. Base PostgreSQL perdue ou altérée

1. Choisir dans Scalingo la dernière sauvegarde antérieure à l'incident (tableau de bord, onglet des sauvegardes de l'addon PostgreSQL de `euphrosyne-production`).
2. Télécharger l'archive (`.tar.gz`) et l'extraire : elle contient un dump PostgreSQL au format personnalisé. `pg_restore --list <dump>` permet de vérifier qu'il est lisible.
3. Préparer une base PostgreSQL vide, de même version que la production, de préférence un nouvel addon dans la région de production.
4. Restaurer :

   ```bash
   pg_restore --no-owner --no-privileges --no-comments -d <base cible> <dump>
   ```
5. Contrôler : `python manage.py migrate --check` sans migration manquante ; nombre de projets, de runs et d'utilisateurs conforme aux derniers chiffres connus.
6. Faire pointer la Plateforme sur la base restaurée (variable de connexion à la base de l'application Scalingo), redémarrer, ouvrir la Plateforme et se connecter.
7. Alternative : restauration en place depuis le tableau de bord Scalingo. Elle remplace la base actuelle : à n'utiliser que si celle-ci est perdue.
8. Reconstruire l'index de recherche (S4).

Les données saisies depuis la dernière sauvegarde (24 h au plus) sont perdues : le dire aux utilisateurs.

### S2. Fichiers HOT supprimés, écrasés ou corrompus

1. Lister les points de restauration du coffre `Euphrosyne-backup-vault` (portail Azure, éléments de sauvegarde, ou `az backup recoverypoint list`) et choisir le point antérieur à l'incident.
2. Créer un Azure Fileshare vide dans le même compte : ce sera la cible de la restauration.

   ```bash
   az storage share-rm create --storage-account euphroprodsa -g Euphrosyne \
     -n <fileshare cible> --quota 10
   ```

3. Restaurer **à côté**, jamais à l'emplacement d'origine :

   ```bash
   az backup restore restore-azurefiles -g Euphrosyne -v Euphrosyne-backup-vault \
     -c "StorageContainer;storage;euphrosyne;euphroprodsa" \
     -i "AzureFileShare;<élément du partage HOT>" -r <point de restauration> \
     --restore-mode AlternateLocation --target-storage-account euphroprodsa \
     --target-file-share <fileshare cible> --target-folder <dossier cible> \
     --resolve-conflict Skip --source-file-path "projects/<chemin>" \
     --source-file-type Directory
   ```

   Utiliser `--source-file-type File` pour un fichier seul.
4. Suivre l'avancement avec `az backup job show` jusqu'à l'état terminé.
5. Contrôler que les fichiers attendus sont présents dans le fileshare cible (nombre, tailles, dates d'écriture) et ouvrir un échantillon.
6. Copier les fichiers restaurés vers le fileshare de production, à leur emplacement d'origine. Pour une restauration par dossier, l'arborescence est recréée sous le dossier cible. Pour la restauration d'un fichier seul, le fichier est placé directement dans le dossier cible, sans son chemin d'origine : le remettre au bon endroit. Vérifier ensuite les droits d'accès.
7. Supprimer le contenu du fileshare cible.

Perte du partage entier : restaurer avec `az backup restore restore-azurefileshare` vers un fileshare neuf, puis remettre en place. Prévoir environ une journée pour 1 To, plus la remise en service.

### S3. Fichiers COOL (stockage Blob)

**Blob supprimé ou écrasé.** Avec le versioning actif, annuler la suppression ne suffit pas : le blob supprimé devient une version précédente.

1. Lister les versions du blob.
2. Copier la version voulue vers le nom courant : `az storage blob copy start` avec une source de la forme `<URL du blob>?versionid=<identifiant de version>`.
3. Comparer l'empreinte du blob restauré à celle connue.

**Conteneur supprimé.** Le restaurer (portail Azure : conteneurs supprimés, ou `az storage container restore`). Si Azure répond `ContainerBeingDeleted`, réessayer après quelques dizaines de secondes.

**Altération étendue : retour à un instant donné.**

```bash
az storage blob restore --account-name euphroprodsa -g Euphrosyne \
  --time-to-restore <date et heure UTC> \
  --blob-range <conteneur>/<premier nom> <conteneur>/<nom de fin>
```

- La plage va du premier nom (inclus) au nom de fin (exclu). Toujours la **borner** : sans plage, la restauration touche tout le compte.
- La plage doit se terminer sur un nom de blob : « Blob name is empty » signifie qu'elle est refusée, sans effet.
- Durée : environ 1 h. L'instant choisi doit rester dans la fenêtre de restauration du compte.

### S4. Index Elasticsearch à reconstruire

L'index se reconstruit depuis la base. Restaurer d'abord la base si besoin (S1).

1. Vérifier que l'Elasticsearch de production répond (addon Scalingo). S'il est perdu, créer un nouvel addon Elasticsearch et le relier à l'application.
2. Lancer l'indexation depuis l'application de la Plateforme :

   ```bash
   python manage.py index_elasticsearch_catalog
   ```

   Le script `scripts/scalingo_index_and_build_catalog.sh` fait l'indexation puis redéploie le Catalogue de données.
3. Contrôler : nombre de documents de l'index = projets terminés et publics + groupes d'objets distincts liés à ces projets.

**Dépendance à EROS.** Les groupes d'objets issus d'EROS sont enrichis par l'API EROS avec un jeton (`EROS_HTTP_TOKEN`). Si EROS ou le jeton manque, l'option `--skip_eros` permet d'indexer quand même ; ces groupes sont alors indexés sans enrichissement.

### S5. Données Guacamole (MySQL)

1. Choisir l'instant à restaurer (UTC), dans la fenêtre de conservation des sauvegardes du serveur.
2. Restaurer vers un **nouveau** serveur avec `az mysql flexible-server restore`, dans le groupe `Euphrosyne`, la même région, le même sous-réseau délégué (`euphro-prod-sql-subnet` du réseau virtuel `euphro-prod-vm-vnet`) et la même zone DNS privée (`euphrosyne.mysql.database.azure.com`). Le serveur n'est pas joignable depuis l'extérieur.
3. Attendre l'état `Ready` (environ 7 minutes), puis vérifier que la configuration est identique à la source et que la base `guacamole` est présente.
4. Contrôler le contenu des tables depuis le réseau virtuel.
5. Faire pointer l'application Guacamole sur le nouveau serveur (adresse, secrets de connexion, redéploiement).

## 4. Ordre de reprise

1. Base PostgreSQL (S1).
2. Fichiers HOT et COOL (S2, S3).
3. Index Elasticsearch (S4), une fois la base restaurée.
4. Données Guacamole (S5), si nécessaire.

## 5. Après la reprise

- Vérifier la Plateforme de bout en bout : connexion, projets, fichiers d'un projet récent, Catalogue de données.
- Supprimer les ressources temporaires (fileshare cible, serveur MySQL temporaire, conteneurs de test).
- Informer les utilisateurs de la période de données perdue.
- Consigner l'incident, la sauvegarde utilisée, les durées réelles et les écarts avec ce plan, puis corriger ce plan.
