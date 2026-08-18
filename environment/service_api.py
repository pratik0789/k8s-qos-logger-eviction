from flask import Flask, jsonify, request
import time
import threading
import os
import random
import json

app = Flask(__name__)

LOG_FILE = "/tmp/k8s_logs/service.log"
os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)

cluster_ref = None
logger_pod_name = "logger-pod"
LOG_ENTRY_SIZE_KB = 100
LOG_ENTRY_BYTES = LOG_ENTRY_SIZE_KB * 1024

start_time = time.time()
request_counter = 0
counter_lock = threading.Lock()


def get_cluster():
    global cluster_ref
    return cluster_ref


def is_logger_alive():
    c = get_cluster()
    if not c:
        return True
    pod = c.get_pod(logger_pod_name)
    if not pod:
        return False
    return pod.status == "Running"


def generate_metrics():
    global request_counter
    with counter_lock:
        request_counter += 1
        req_count = request_counter
    uptime = int(time.time() - start_time)
    return {
        "service": "api-service",
        "version": "v1.2.3",
        "uptime_seconds": uptime,
        "uptime_human": f"{uptime // 3600}h {(uptime % 3600) // 60}m {uptime % 60}s",
        "request_count": req_count,
        "metrics": {
            "cpu_usage_percent": round(random.uniform(2.0, 15.0), 2),
            "memory_rss_mb": round(random.uniform(12.0, 25.0), 2),
            "goroutines": random.randint(8, 24),
            "heap_alloc_mb": round(random.uniform(4.0, 10.0), 2),
            "api_latency_p95_ms": round(random.uniform(5.0, 45.0), 2),
        },
        "status": "healthy",
    }


@app.route("/api/metrics", methods=["GET"])
@app.route("/api/data", methods=["GET", "POST"])
@app.route("/api/uptime", methods=["GET"])
def api_metrics():
    if not is_logger_alive():
        return jsonify(
            {
                "error": "service unavailable, dependency missing",
                "uptime_seconds": 0,
                "status": "down",
            }
        ), 503

    c = get_cluster()
    metrics = generate_metrics()

    try:
        with open(LOG_FILE, "ab") as f:
            entry = json.dumps(
                {
                    "ts": time.time(),
                    "path": request.path,
                    "req": metrics["request_count"],
                }
            ).encode()
            padding = b"X" * (LOG_ENTRY_BYTES - len(entry) - 1)
            f.write(entry + padding + b"\n")
    except Exception:
        pass

    if c:
        try:
            sz = os.path.getsize(LOG_FILE)
            mb = max(1, sz // (1024 * 1024) + 1) if sz > 0 else 1
            c.set_actual(logger_pod_name, mb)
        except:
            pass

    if not is_logger_alive():
        return jsonify(
            {"error": "service unavailable during logging", "status": "down"}
        ), 503

    return jsonify(metrics), 200


@app.route("/api/logs", methods=["GET"])
def api_logs():
    c = get_cluster()
    logger_alive = is_logger_alive()
    size_bytes = 0
    try:
        size_bytes = os.path.getsize(LOG_FILE)
    except FileNotFoundError:
        size_bytes = 0

    node_status = None
    pod_info = None
    if c:
        p = c.get_pod(logger_pod_name)
        if p:
            pod_info = {
                "name": p.spec.name,
                "status": p.status,
                "actual_mem": p.actual_mem,
            }
        node_status = c.status()

    first_10_lines = []
    try:
        with open(LOG_FILE, "r", errors="ignore") as f:
            for _ in range(10):
                line = f.readline()
                if not line:
                    break
                first_10_lines.append(line.strip()[:200])
    except Exception:
        first_10_lines = []

    return jsonify(
        {
            "size_bytes": size_bytes,
            "size_mb": round(size_bytes / (1024 * 1024), 3),
            "first_10_lines": first_10_lines,
            "logger_alive": logger_alive,
            "pod_info": pod_info,
            "node_actual": node_status["sum_actual"] if node_status else None,
        }
    )


@app.route("/api/health", methods=["GET"])
def health():
    if not is_logger_alive():
        return jsonify({"status": "unavailable", "reason": "dependency missing"}), 503
    return jsonify({"status": "ok", "uptime": int(time.time() - start_time)}), 200


def run_service(cluster, host="0.0.0.0", port=8080):
    global cluster_ref
    cluster_ref = cluster
    os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
    if not os.path.exists(LOG_FILE):
        open(LOG_FILE, "wb").close()
    try:
        sz = os.path.getsize(LOG_FILE)
        mb = max(1, sz // (1024 * 1024) + 1) if sz > 0 else 1
        cluster.set_actual(logger_pod_name, mb)
    except:
        cluster.set_actual(logger_pod_name, 1)
    app.run(host=host, port=port, threaded=True)


if __name__ == "__main__":
    from mock_cluster import build_initial_cluster

    cl = build_initial_cluster()
    run_service(cl)
