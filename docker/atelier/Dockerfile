# Atelier de Jarvis : execute le code Python ecrit par le modele, ISOLE de la machine.
#
#   docker build -t jarvis-atelier docker/atelier
#
# Bibliotheques d'ingenieur preinstallees (calcul, simulation, donnees, graphiques).
# Le conteneur tourne sans reseau, en lecture seule, sans privileges, avec memoire,
# processeur et nombre de processus limites (voir core/atelier.py). Seul /work, un
# dossier jetable cree pour chaque execution, est inscriptible.
FROM python:3.12-slim

RUN pip install --no-cache-dir \
        numpy==2.2.6 scipy==1.15.3 sympy==1.14.0 pandas==2.3.0 \
        matplotlib==3.10.3 pint==0.24.4 \
        pillow==11.2.1 openpyxl==3.1.5 python-docx==1.1.2 reportlab==4.4.1 qrcode==8.2

# Graphiques sans ecran ; verification a la construction.
ENV MPLBACKEND=Agg
RUN python -c "import numpy, scipy, sympy, pandas, matplotlib, pint, PIL, openpyxl, docx, reportlab, qrcode; print('atelier OK')"

WORKDIR /work
USER 65534:65534
CMD ["python3"]
