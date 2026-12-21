FROM t28-ubuntu:2cdbdced2e49
ENV DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 TZ=Etc/UTC
RUN apt-get -o Acquire::Retries=3 -o Acquire::Languages=none update \
 && apt-get install -y --no-install-recommends ca-certificates python3 python3-pip python3-venv python3-uno libreoffice-calc fonts-dejavu-core fonts-liberation fonts-crosextra-carlito git build-essential cmake pkg-config ninja-build autotools-dev autoconf automake libtool libsqlite3-dev libssl-dev zlib1g-dev sqlite3 jq unzip zip xz-utils rsync file tree less patch vim-tiny ripgrep gawk bc diffutils procps findutils time util-linux locales bash-completion nodejs \
 && apt-get clean && rm -rf /var/lib/apt/lists/*
COPY wheels /tmp/wheels
RUN python3 -m pip install --no-index --no-cache-dir --no-compile --break-system-packages --find-links=/tmp/wheels /tmp/wheels/*.whl \
 && rm -rf /tmp/wheels && mkdir -p /app \
 && python3 -c 'import uno,openpyxl,pytest,pandas,numpy,scipy,yaml; print(openpyxl.__version__)'
WORKDIR /app
