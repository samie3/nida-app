# Nida SIM Box: Asterisk + chan_quectel (EC25 modems) + a small health reporter.
#
# LICENSE NOTE: Asterisk and chan_quectel are GPL. This image is a SEPARATE service: the Nida product
# only talks to it over the network (ARI HTTP + AudioSocket TCP) and never links its code.
#
# Build:  docker compose --profile simbox build simbox
# Status: the build steps follow the chan_quectel README; NOT yet built on real hardware (see
#         docs/SIMBOX_SETUP.md, "unverified").
FROM ubuntu:24.04

# Asterisk version shipped by Ubuntu 24.04 (apt "asterisk" 1:20.6.0). chan_quectel must be built for it.
ARG AST_VERSION=20.6.0
ARG CHAN_QUECTEL_REPO=https://github.com/IchthysMaranatha/asterisk-chan-quectel.git
ARG CHAN_QUECTEL_REF=master
ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      asterisk asterisk-modules asterisk-dev asterisk-core-sounds-en \
      build-essential autoconf automake libtool pkg-config git ca-certificates \
      libsqlite3-dev libasound2-dev alsa-utils usbutils python3 tini \
 && rm -rf /var/lib/apt/lists/*

# chan_quectel: ./bootstrap && ./configure --with-astversion=X DESTDIR=<modules dir> && make && make install
# Ubuntu keeps Asterisk modules in /usr/lib/<arch>-linux-gnu/asterisk/modules, which chan_quectel's configure
# does not guess, so we find the folder (next to app_audiosocket.so) and pass it as DESTDIR.
RUN MODDIR="$(dirname "$(find /usr/lib -name app_audiosocket.so | head -n1)")" \
 && test -n "$MODDIR" && test -d "$MODDIR" \
 && git clone --depth 50 "$CHAN_QUECTEL_REPO" /usr/src/chan_quectel \
 && cd /usr/src/chan_quectel \
 && git checkout "$CHAN_QUECTEL_REF" \
 && ./bootstrap \
 && ./configure --with-astversion="$AST_VERSION" --with-asterisk=/usr/include DESTDIR="$MODDIR" \
 && make \
 && make install \
 && test -f "$MODDIR/chan_quectel.so" \
 && echo "chan_quectel installed in $MODDIR"

COPY config/ /opt/nida/templates/
COPY health_reporter.py sms_gateway.py modem.py entrypoint.sh /opt/nida/
RUN chmod +x /opt/nida/entrypoint.sh \
 && usermod -a -G dialout,audio asterisk

# 8088 = ARI (HTTP, private network only). 8089 = SMS gateway (private network only, token). The voice-worker's AudioSocket port is on the cloud side.
EXPOSE 8088 8089
ENTRYPOINT ["/usr/bin/tini", "--", "/opt/nida/entrypoint.sh"]
