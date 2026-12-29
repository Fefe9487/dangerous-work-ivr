# Ubuntu official multi-platform image digest and Asterisk project release checksum.
FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09 AS build
ARG ASTERISK_VERSION=22.12.0
ARG ASTERISK_SHA256=f8b2ba98aac6c4ff3376bc0a2868bea6ed577ca684efb7ec739ae6e8ce6e35e2
ARG BUILD_JOBS=4
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    build-essential ca-certificates curl patch pkg-config python3 libedit-dev \
    libjansson-dev libsqlite3-dev libssl-dev libxml2-dev uuid-dev && \
    rm -rf /var/lib/apt/lists/*
WORKDIR /build
RUN curl --fail --silent --show-error --location --retry 3 \
    "https://downloads.asterisk.org/pub/telephony/asterisk/releases/asterisk-${ASTERISK_VERSION}.tar.gz" -o source.tar.gz && \
    echo "${ASTERISK_SHA256}  source.tar.gz" | sha256sum --check && \
    tar xzf source.tar.gz --strip-components=1
RUN ./configure --with-pjproject-bundled --with-jansson --with-ssl --without-dahdi && \
    make menuselect.makeopts && \
    menuselect/menuselect --disable-category MENUSELECT_CORE_SOUNDS \
        --disable-category MENUSELECT_MOH --disable-category MENUSELECT_EXTRA_SOUNDS menuselect.makeopts && \
    make -j"${BUILD_JOBS}" && make DESTDIR=/output install

FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    libedit2 libjansson4 libsqlite3-0 libssl3t64 libxml2 libuuid1 libncurses6 \
    python3 python3-yaml tzdata && rm -rf /var/lib/apt/lists/* && \
    groupadd --gid 10001 asterisk && useradd --uid 10001 --gid asterisk --no-create-home asterisk && \
    install -d -o asterisk -g asterisk -m 0700 /run/ivr /var/lib/asterisk /var/log/asterisk /var/spool/asterisk
COPY --from=build /output/usr/sbin/asterisk /usr/sbin/asterisk
COPY --from=build /output/usr/lib/asterisk/ /usr/lib/asterisk/
COPY --from=build /output/usr/lib/libasterisk*.so* /usr/lib/
COPY --from=build /output/var/lib/asterisk/ /usr/share/asterisk/
WORKDIR /app
COPY asterisk/ asterisk/
COPY scripts/ scripts/
COPY tests/ tests/
COPY config/ config/
COPY sounds/ sounds/
RUN chmod 0755 /app/scripts/*.sh
ENV TZ=Asia/Taipei PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
ENTRYPOINT ["/app/scripts/entrypoint.sh"]
