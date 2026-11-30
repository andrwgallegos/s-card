FROM nginx:1.28-alpine
COPY frontend/nginx.conf /etc/nginx/conf.d/default.conf
COPY frontend/*.mjs frontend/*.css frontend/*.svg frontend/index.html /usr/share/nginx/html/
COPY frontend/public/ /usr/share/nginx/html/public/
COPY evidence/sprint5/ringtone-demo.mp4 evidence/sprint5/source-comparison.png /usr/share/nginx/html/public/demo-backup/
COPY data/processed/manifest.json evidence/sprint5/browser-run.json evidence/showcase/character-transfer-exais-v2.json /usr/share/nginx/html/public/release/
COPY docs/sprint5/Team7_Poster.pdf docs/sprint5/architecture.svg docs/sprint5/sequence.svg /usr/share/nginx/html/public/release/
EXPOSE 8680
