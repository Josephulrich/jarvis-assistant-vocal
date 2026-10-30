# Image isolee pour executer les scripts CadQuery generes par Jarvis (tools/cad.py).
#
#   docker build -t jarvis-cadquery docker/cad
#
# Le script executeur (executer.py) n'est PAS copie dans l'image : tools/cad.py le
# monte en lecture seule a chaque execution, donc le modifier ne demande pas de
# reconstruire l'image. Le conteneur tourne sans reseau, en lecture seule et sans
# privileges (voir commande_docker dans tools/cad.py).
FROM python:3.12-slim

# Bibliotheques systeme requises par OCP (noyau OpenCascade de CadQuery).
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libxrender1 libxext6 libx11-6 \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir cadquery==2.5.2

# Verification a la construction : CadQuery importe et exporte un STEP.
RUN python -c "import cadquery as cq; cq.exporters.export(cq.Workplane().box(1, 1, 1), '/tmp/t.step'); print('CadQuery OK', cq.__version__)"

WORKDIR /work
USER 65534:65534
CMD ["python3"]
