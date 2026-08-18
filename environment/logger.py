import time
import threading
import os

LOG_FILE = "/tmp/k8s_logs/service.log"


class LoggerPod:
    def __init__(self, cluster, flush_interval=600):
        self.cluster = cluster
        self.flush_interval = flush_interval
        self.running = True
        self.pod_name = "logger-pod"

    def flush_loop(self):
        while self.running:
            time.sleep(self.flush_interval)
            pod = self.cluster.get_pod(self.pod_name)
            if not pod or pod.status != "Running":
                # logger evicted, stop flushing, service will stay down
                print(
                    "[logger] pod not running, stopping flush loop, service dependency lost"
                )
                return
            # flush file
            try:
                if os.path.exists(LOG_FILE):
                    open(LOG_FILE, "w").close()
                    print("[logger] flushed logs, file cleared, freeing memory")
                    self.cluster.set_actual(self.pod_name, 1)
            except Exception as e:
                print(f"[logger] flush error {e}")

    def start(self):
        t = threading.Thread(target=self.flush_loop, daemon=True)
        t.start()


if __name__ == "__main__":
    from mock_cluster import build_initial_cluster
    import service_api

    cluster = build_initial_cluster()
    logger = LoggerPod(cluster, flush_interval=600)
    logger.start()
    service_api.run_service(cluster)
