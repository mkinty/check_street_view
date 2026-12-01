"""Exceptions métier.

La distinction absence RÉELLE / erreur TRANSITOIRE est reprise de
babayaga_app : seul un ZERO_RESULTS de Google est une vraie absence ; un
OVER_QUERY_LIMIT / UNKNOWN_ERROR (fréquent en traitement parallèle) ne doit
JAMAIS produire un faux « non ».
"""


class SVCheckError(Exception):
    """Base des erreurs de l'application."""


class TransientError(SVCheckError):
    """Throttling / réseau : réessayer plus tard, ce n'est PAS une absence."""


class NoStreetViewError(SVCheckError):
    """Aucun panorama trouvé malgré tous les rayons (absence réelle)."""


class AddressNotFoundError(SVCheckError):
    """Le géocodage ne trouve pas l'adresse (ZERO_RESULTS)."""


class ApiDeniedError(SVCheckError):
    """Clé API absente / refusée (REQUEST_DENIED) : arrêt du traitement."""


class ExcelFormatError(SVCheckError):
    """Fichier Excel inexploitable (pas de colonne Adresse…)."""
