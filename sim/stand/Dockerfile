FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends systemd systemd-sysv dbus python3 ca-certificates curl procps iproute2
COPY aircastd aircast-fc-tools /usr/local/bin/
COPY aircastd.service aircast-fc-tools.service /etc/systemd/system/
COPY aircast-fc-tools.json /etc/aircast/extensions/aircast-fc-tools.json
COPY telemetry.json /var/lib/aircastd/telemetry.json
RUN mkdir -p /usr/lib/aircast-fc-tools && printf '#!/bin/sh\n' >/usr/lib/aircast-fc-tools/prepare && chmod +x /usr/lib/aircast-fc-tools/prepare \
  && systemd-sysusers --inline 'u aircast-fc-tools -' \
  && systemctl enable aircastd aircast-fc-tools && systemctl mask systemd-resolved systemd-networkd-wait-online
RUN mkdir -p /tmp/aircastd/DEBIAN && printf 'Package: aircastd\nVersion: 1.1.0\nArchitecture: arm64\nMaintainer: stand <stand@localhost>\nDescription: the binary above\n' >/tmp/aircastd/DEBIAN/control \
  && dpkg-deb -b /tmp/aircastd /tmp/aircastd.deb && dpkg -i /tmp/aircastd.deb && touch /etc/apt/sources.list.d/aircast.list
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
