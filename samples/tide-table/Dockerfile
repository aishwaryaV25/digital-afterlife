FROM python:3.11-slim
WORKDIR /project
COPY . .
RUN python -I -m pip install --no-index --find-links vendor --require-hashes -r requirements.txt
USER 65532:65532
CMD ["python", "tides.py"]
