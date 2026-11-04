"""Pont vers la synthese vocale.

Permet aux outils (ex. le minuteur) de parler sans dependre de jarvis.py,
ce qui evite les imports circulaires. jarvis enregistre sa fonction `dire`
via definir_parleur() au demarrage.
"""
_parleur = None
_occupe = None


def definir_parleur(fonction):
    global _parleur
    _parleur = fonction


def definir_occupe(fonction):
    global _occupe
    _occupe = fonction


def occupe():
    """Vrai pendant un echange : une annonce spontanee attend qu'il soit fini."""
    return _occupe is not None and _occupe()


def parler(texte):
    if _parleur is not None:
        _parleur(texte)
