FROM python:3.12-slim-bookworm@sha256:139b4d7d7a59d354cc889099e972f4b3e1652b71ee03209024e74c76660d8ac7
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 AGENTPIER_HOME=/data/runtime HOME=/data PATH=/opt/model/node_modules/node-linux-x64/bin:/usr/local/bin:/usr/bin:/bin
WORKDIR /app
COPY .local/engine/assets/wheels /tmp/wheels
COPY runtime/engine/linux-amd64.txt /tmp/requirements.txt
RUN pip install --no-index --no-cache-dir --find-links /tmp/wheels --require-hashes -r /tmp/requirements.txt && rm -r /tmp/wheels && install -d -o 10001 -g 10001 -m 0700 /data/runtime /vault/private
COPY --chmod=755 .local/engine/assets/temporal /usr/local/bin/temporal
COPY .local/engine/assets/node_modules /opt/model/node_modules
COPY --chmod=644 .local/engine/assets/package.json .local/engine/assets/smol.gguf /opt/model/
RUN chmod -R a+rX /opt/model && node --version && temporal --version
COPY .local/pi/node_modules /app/node_modules
COPY agentpier /app/agentpier
RUN chmod -R a+rX /app/node_modules /app/agentpier
USER 10001:10001
RUN node --input-type=module -e "import {AgentHarness} from '@earendil-works/pi-agent-core'" && node --check /app/agentpier/pi.mjs && test -s /app/agentpier/manage.html && test -s /app/agentpier/manage.js
ENTRYPOINT ["python","-m","agentpier.box"]
