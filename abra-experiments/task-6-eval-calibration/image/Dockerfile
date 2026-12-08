FROM python@sha256:e123d49d13f666b842ae2b925bf30703910481c67c89edc0a6b42e09d2b2168d AS deps
COPY wheels /wheels
COPY wheels.sha256 /wheels/
RUN cd /wheels && sha256sum -c wheels.sha256 && pip install --no-cache-dir --no-index --no-compile --prefix=/deps *.whl
FROM python@sha256:e123d49d13f666b842ae2b925bf30703910481c67c89edc0a6b42e09d2b2168d
COPY deb /debs
COPY deb.sha256 /debs/
RUN cd /debs && sha256sum -c deb.sha256 && dpkg -i *.deb && cd / && rm -rf /debs && useradd -m -s /bin/bash reader && mkdir -p /app/corpus && chmod 1777 /app && chmod 0555 /app/corpus
COPY --from=deps /deps /usr/local
COPY pdf-page /usr/local/bin/pdf-page
RUN chmod 755 /usr/local/bin/pdf-page
WORKDIR /app
USER reader
