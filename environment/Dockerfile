FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y python3 python3-pip curl && apt-get clean

WORKDIR /app

# Copy all files from environment build context (which is the environment directory)
COPY . /app/environment/
# Also copy visible from within environment
COPY visible /app/visible/

RUN pip3 install --break-system-packages flask pyyaml requests pytest pytest-json-ctrf

RUN mkdir -p /tmp/k8s_logs && chmod 777 /tmp/k8s_logs && mkdir -p /app && chmod 777 /app
