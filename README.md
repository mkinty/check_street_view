# Check Street View

Outil Tkinter qui vérifie, pour chaque adresse d'un ou plusieurs fichiers Excel
d'audit, s'il existe une vue Street View exploitable, puis exporte le fichier
complété :

- **Présence Street View** : `oui` / `non` (`indéterminé` seulement si Google
  n'a pas pu répondre, par exemple en cas de throttling persistant) ;
- **Lien Street View** : lien vers le panorama trouvé, orienté vers l'adresse
  (rempli uniquement quand la réponse est `oui`).

Il n'y a ni génération de PPTX, ni détection YOLO, ni analyse Golem. Seule
l'API **Street View Metadata** est appelée, et elle est gratuite (aucune image
n'est téléchargée).

## Lancer

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\pip install -e .[dev]
.\.venv\Scripts\python main.py                 # interface
.\.venv\Scripts\python -m svcheck --cli LOT58006\audit_58006.xlsx --out C:\exports   # sans interface
```

Clé API Google : à saisir dans **⚙ Paramètres**, ou dans un fichier `.env` à la
racine (non versionné) :

```
SVCHECK_API_KEY=...
SVCHECK_MAPS_SIGNING_SECRET=...   # optionnel
```

Les noms de variables de babayaga_app (`BABAYAGA_API_KEY`,
`BABAYAGA_MAPS_SIGNING_SECRET`) sont aussi reconnus.

## Recherche Street View (même logique que babayaga_app)

1. Point de l'adresse : **X BAN/Y BAN** en priorité, sinon **X ID immeuble**,
   sinon géocodage (BAN, puis Google en repli). Le Lambert 93 et la virgule
   décimale française sont gérés.
2. Les rayons de recherche sont essayés **les uns après les autres**
   (50 → 100 → 200 m par défaut), avec le filtre « extérieur ».
3. En dernier recours, une recherche **sans le filtre extérieur** (vues
   contribuées).
4. Si le point exact n'a aucune vue, des **positions de secours** sont testées
   à 30 puis 60 m, dans les 4 directions.
5. Une caméra située à plus de **200 m** (distance max) de l'adresse donne
   `non`, car la vue est trop éloignée.
6. Un throttling Google n'est jamais compté comme une absence : il est
   réessayé, avec une pause commune à tous les workers. Les adresses encore en
   échec passent dans un **second passage** automatique en fin de lot.

Tous ces réglages se modifient dans **⚙ Paramètres** et sont enregistrés dans
`~/.check_street_view/config.json`.

## Import et export

- **Import** : un ou plusieurs fichiers, ou un dossier entier (scan récursif).
  L'onglet utilisé est `Audit` s'il existe, sinon l'onglet actif. Les colonnes
  sont reconnues par leur nom.
- **Export** (automatique en fin de traitement, ou bouton *Exporter*) : chaque
  fichier est recopié tel quel (onglets, styles, formules conservés) et
  complété. La colonne `Lien Street View` existante est réutilisée ; sinon elle
  est ajoutée en fin de tableau, comme `Présence Street View`. Les fichiers
  sont déposés dans `Check Street View AAAA-MM-JJ_HHhMM/` (dossier choisi dans
  les paramètres, le Bureau par défaut). S'il y a plusieurs fichiers, un
  classeur consolidé `COMPLET` est ajouté.

## Architecture

```
svcheck/
  config/       settings (réglages + valeurs par défaut), store (config.json, .env)
  models/       AddressItem, SVResult, SVStatus, exceptions — aucune dépendance
  services/     geo (Lambert, distances), rate_limiter, google_api (HTTP),
                streetview (algorithme de recherche), excel_reader, excel_writer,
                batch (parallélisme + second passage)
  controllers/  app_controller : import → traitement → export, sans Tkinter
  ui/           theme, main_window, settings_dialog (Tkinter)
tests/          tests unitaires hors réseau (faux client Google)
```

Chaque couche n'importe que des couches inférieures. L'interface ne fait aucun
appel réseau : elle lit une file d'évènements remplie par le contrôleur.

## Tests

```powershell
.\.venv\Scripts\python -m pytest
```
