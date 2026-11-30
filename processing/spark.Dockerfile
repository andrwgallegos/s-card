# The team's pinned Spark image plus numpy, which pyspark.ml needs on the driver
# and on every executor. pytest lets the Spark tests run inside the same image.
ARG SPARK_IMAGE=apache/spark:4.1.4-scala2.13-java21-python3-ubuntu
FROM ${SPARK_IMAGE}
USER root
RUN python3 -m pip install --no-cache-dir numpy==2.2.6 pytest==8.3.5 \
 && ln -s /opt/spark/python/lib/py4j-*-src.zip /opt/spark/python/lib/py4j-src.zip
ENV PYTHONPATH=/opt/spark/python:/opt/spark/python/lib/py4j-src.zip
USER spark
RUN python3 -c "import numpy; from pyspark.ml.classification import LogisticRegression"
