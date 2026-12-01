"""Check Street View — vérifie la présence de Street View pour les adresses
d'un ou plusieurs fichiers Excel d'audit et complète « Présence Street View »
(oui/non) + « Lien Street View ».

Couches (de la plus basse à la plus haute, chacune n'importe que les couches
inférieures) :

    config/       réglages (dataclass) + chargement/sauvegarde + .env
    models/       structures de données pures (adresse, résultat, exceptions)
    services/     effets de bord : géo, API Google/BAN, Excel, traitement par lot
    controllers/  orchestration import → traitement → export (sans Tkinter)
    ui/           interface Tkinter
"""

# === FORCE IPv4 (même correctif que babayaga_app : timeouts de 60 s sur
# les API Google quand la résolution IPv6 est cassée sur le poste) ===
# Doit s'exécuter avant tout usage de requests/urllib3.
import socket

import urllib3.util.connection as _urllib3_cn

_urllib3_cn.allowed_gai_family = lambda: socket.AF_INET

__version__ = "1.0.0"
