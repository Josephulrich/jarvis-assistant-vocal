# Tor de Jarvis : sort sur internet sans donner l'adresse IP du PC, curseur du cerveau sur local.
#
#   docker build -t jarvis-tor docker/tor
#
# Jarvis lance le conteneur tout seul (core/anonymat.py). Le port n'est publie que sur
# 127.0.0.1 : rien d'autre que ce PC ne peut s'en servir.
FROM alpine:3.20

RUN apk add --no-cache tor=0.4.8.21-r0 || apk add --no-cache tor

RUN printf 'SocksPort 0.0.0.0:9050\nDataDirectory /var/lib/tor\nLog notice stdout\n' > /etc/tor/torrc

RUN mkdir -p /var/lib/tor && chown -R tor /var/lib/tor && chmod 700 /var/lib/tor
VOLUME /var/lib/tor
USER tor
CMD ["tor", "-f", "/etc/tor/torrc"]
