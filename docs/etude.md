# Compagnon d'étude

Demande « interroge-moi sur ce chapitre » après avoir ouvert un cours ; tu peux
aussi nommer directement un PDF, document Word ou texte. L'outil génère jusqu'à
dix questions sans réponses à partir du cours avec Ollama sur `localhost`.

Le dépôt de fichiers dans le HUD est un autre flux : joins un ou plusieurs
documents puis demande leur résumé ou des questions dans la zone de chat. Leur
texte est extrait localement, mais suit ensuite le mode actif du chat ; en mode
hybride ou qualité, il peut donc être transmis au fournisseur cloud configuré.
Les PDF scannés et les images raster utilisent l'OCR local. Vérifie le résultat
OCR si la qualité est faible. Les pièces jointes du chat ne sont pas conservées ;
les limites de formats et de taille sont décrites dans [panneau.md](./panneau.md).
