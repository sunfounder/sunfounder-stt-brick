FROM ghcr.io/arduino/app-bricks/python-apps-base:0.14.1

LABEL org.opencontainers.image.source="https://github.com/sunfounder/sunfounder-stt-brick" \
      org.opencontainers.image.licenses="MIT"

USER root
RUN mkdir -p /app/.cache /app/audio_output \
    && chown -R 1000:1000 /app/.cache /app/audio_output

# Dependencies change less often than the source: keep them in a cacheable layer.
COPY container/requirements.txt /tmp/stt-requirements.txt
# python-apps-base 0.14.1 ships uv and no pip entry point.
RUN uv pip install --system --no-cache-dir -r /tmp/stt-requirements.txt

# The models live in this shared image only; they are too large for the registry zip.
COPY container/download_models.py /tmp/download_models.py
RUN python3 /tmp/download_models.py

COPY src/sunfounder/stt /app/bricks/sunfounder/stt
ENV PYTHONPATH=/app/bricks
ENV HF_HUB_OFFLINE=1

USER arduino
ENTRYPOINT ["python3", "-u", "/app/bricks/sunfounder/stt/server.py"]
