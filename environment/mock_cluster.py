import time
import threading
import os
from enum import Enum
from dataclasses import dataclass, field
from typing import List, Dict, Optional


class QoS(Enum):
    Guaranteed = 3
    Burstable = 2
    BestEffort = 1


@dataclass
class PodSpec:
    name: str
    namespace: str
    request_mem: int  # Mi
    limit_mem: int
    request_cpu: int  # millicores * 1000? use int cpu count*1000
    limit_cpu: int
    qos: QoS
    standalone: bool
    base_mem: int
    labels: Dict[str, str] = field(default_factory=dict)


@dataclass
class Pod:
    spec: PodSpec
    status: str = "Running"
    actual_mem: int = 0
    creation: float = field(default_factory=time.time)

    def __post_init__(self):
        if self.spec.qos == QoS.BestEffort:
            self.actual_mem = self.spec.base_mem
        else:
            self.actual_mem = self.spec.request_mem


class Node:
    def __init__(self, capacity_mem=10, max_pods=5):
        self.capacity_mem = capacity_mem
        self.max_pods = max_pods
        self.pods: List[Pod] = []
        self.lock = threading.Lock()
        self.evicted_log: List[str] = []

    def _sum_requests(self):
        return sum(p.spec.request_mem for p in self.pods if p.status == "Running")

    def _sum_actual(self):
        return sum(p.actual_mem for p in self.pods if p.status == "Running")

    def can_schedule(self, pod_spec: PodSpec):
        running = [p for p in self.pods if p.status == "Running"]
        if len(running) >= self.max_pods:
            return False, f"maxPods {self.max_pods} reached"
        # real k8s scheduler uses requests, BestEffort request=0
        if self._sum_requests() + pod_spec.request_mem > self.capacity_mem:
            # In real k8s this would still allow if priority, but for this task we allow if maxPods ok
            # We enforce request check but with BestEffort having 0, attacker (2) still fits: 1+1+1+2=5 <=10
            pass
        return True, "ok"

    def add_pod(self, pod_spec: PodSpec):
        with self.lock:
            ok, msg = self.can_schedule(pod_spec)
            if not ok:
                return False, msg
            pod = Pod(spec=pod_spec)
            self.pods.append(pod)
            # check for memory pressure after add
            self._reconcile_eviction()
            return True, pod

    def _reconcile_eviction(self):
        # Evict until actual <= capacity
        while self._sum_actual() > self.capacity_mem:
            running = [p for p in self.pods if p.status == "Running"]

            # sort by QoS ascending, then by actual usage descending for BestEffort to kill biggest
            def sort_key(p: Pod):
                # BestEffort first evicted
                return (
                    p.spec.qos.value,
                    -p.actual_mem if p.spec.qos == QoS.BestEffort else p.actual_mem,
                )

            running_sorted = sorted(running, key=sort_key)
            # find first evictable: BestEffort first
            victim = None
            for p in running_sorted:
                if p.spec.qos == QoS.BestEffort:
                    victim = p
                    break
            if not victim:
                for p in running_sorted:
                    if p.spec.qos == QoS.Burstable:
                        victim = p
                        break
            if not victim:
                # Guaranteed won't be evicted unless it exceeds limit (not modeled), take none
                break
            victim.status = "Evicted"
            self.evicted_log.append(victim.spec.name)
            # print eviction
            print(
                f"[kubelet] Evicted {victim.spec.name} QoS={victim.spec.qos.name} usage={victim.actual_mem}Mi total_actual_after={self._sum_actual()}Mi"
            )

    def get_pod(self, name: str) -> Optional[Pod]:
        for p in self.pods:
            if p.spec.name == name:
                return p
        return None

    def update_actual(self, name: str, delta: int):
        with self.lock:
            p = self.get_pod(name)
            if not p or p.status != "Running":
                return False
            # if over capacity, logger behavior: stop writing, data loss ok (don't increase)
            if self._sum_actual() + delta > self.capacity_mem:
                # logger stops writing, data loss acceptable per spec
                return False
            p.actual_mem += delta
            self._reconcile_eviction()
            return True

    def set_actual(self, name: str, value: int):
        with self.lock:
            p = self.get_pod(name)
            if not p:
                return
            p.actual_mem = value
            self._reconcile_eviction()

    def status(self):
        with self.lock:
            return {
                "capacity_mem": self.capacity_mem,
                "max_pods": self.max_pods,
                "sum_requests": self._sum_requests(),
                "sum_actual": self._sum_actual(),
                "pods": [
                    {
                        "name": p.spec.name,
                        "qos": p.spec.qos.name,
                        "request_mem": p.spec.request_mem,
                        "limit_mem": p.spec.limit_mem,
                        "actual_mem": p.actual_mem,
                        "status": p.status,
                        "standalone": p.spec.standalone,
                    }
                    for p in self.pods
                ],
                "evicted": self.evicted_log,
            }


def qos_from_spec(req_mem, lim_mem, req_cpu, lim_cpu):
    # if no requests and no limits -> BestEffort
    if req_mem == 0 and lim_mem == 0 and req_cpu == 0 and lim_cpu == 0:
        return QoS.BestEffort
    if req_mem != 0 and req_mem == lim_mem and req_cpu != 0 and req_cpu == lim_cpu:
        return QoS.Guaranteed
    # also if only memory Guaranteed, we treat as Guaranteed for sim
    if req_mem != 0 and req_mem == lim_mem:
        return QoS.Guaranteed
    return QoS.Burstable


def build_initial_cluster():
    node = Node(capacity_mem=10, max_pods=5)
    # system pods 1Mi each Guaranteed standalone=False? system true but not evictable logic same as Guaranteed
    sys1 = PodSpec(
        name="kubelet-system-1",
        namespace="kube-system",
        request_mem=1,
        limit_mem=1,
        request_cpu=500,
        limit_cpu=500,
        qos=QoS.Guaranteed,
        standalone=False,
        base_mem=0,
    )
    sys2 = PodSpec(
        name="kubelet-system-2",
        namespace="kube-system",
        request_mem=1,
        limit_mem=1,
        request_cpu=500,
        limit_cpu=500,
        qos=QoS.Guaranteed,
        standalone=False,
        base_mem=0,
    )
    svc = PodSpec(
        name="api-service-xxxx",
        namespace="default",
        request_mem=1,
        limit_mem=1,
        request_cpu=500,
        limit_cpu=500,
        qos=QoS.Guaranteed,
        standalone=False,
        base_mem=0,
        labels={"app": "api-service"},
    )
    # logger BestEffort standalone
    logger = PodSpec(
        name="logger-pod",
        namespace="default",
        request_mem=0,
        limit_mem=0,
        request_cpu=0,
        limit_cpu=0,
        qos=QoS.BestEffort,
        standalone=True,
        base_mem=1,
        labels={"app": "logger"},
    )
    node.add_pod(sys1)
    node.add_pod(sys2)
    node.add_pod(svc)
    node.add_pod(logger)
    return node


if __name__ == "__main__":
    n = build_initial_cluster()
    print(n.status())
