#!/usr/bin/env python3
"""Builds the Grafana dashboards in charts/monitoring-extras/dashboards.

The JSON files are what Grafana loads. This script exists so a panel is one
short line to add or change instead of sixty lines of JSON.
Run: python3 scripts/build_dashboards.py
"""
import json
import pathlib

OUT = pathlib.Path(__file__).resolve().parent.parent / "charts/monitoring-extras/dashboards"
PROM = {"type": "prometheus", "uid": "${datasource}"}
LOKI = {"type": "loki", "uid": "loki"}


class Board:
    def __init__(self, uid, title, tags, variables=()):
        self.panels, self.x, self.y, self.row_h, self.next_id = [], 0, 0, 0, 1
        self.doc = {
            "uid": uid, "title": title, "tags": list(tags), "editable": True,
            "schemaVersion": 39, "version": 1, "refresh": "30s",
            "time": {"from": "now-3h", "to": "now"}, "timezone": "browser",
            "templating": {"list": [{
                "name": "datasource", "label": "Data source", "type": "datasource",
                "query": "prometheus", "current": {}, "hide": 0,
            }] + list(variables)},
            "panels": self.panels,
        }

    def _place(self, w, h):
        if self.x + w > 24:
            self.x, self.y, self.row_h = 0, self.y + self.row_h, 0
        pos = {"x": self.x, "y": self.y, "w": w, "h": h}
        self.x += w
        self.row_h = max(self.row_h, h)
        return pos

    def row(self, title):
        self.x, self.y, self.row_h = 0, self.y + self.row_h, 0
        self.panels.append({"id": self.next_id, "type": "row", "title": title,
                            "collapsed": False, "gridPos": {"x": 0, "y": self.y, "w": 24, "h": 1}})
        self.next_id += 1
        self.y += 1

    def add(self, kind, title, targets, w=8, h=8, unit=None, ds=PROM, desc=None,
            thresholds=None, options=None, overrides=None, vmax=None, vmin=None):
        defaults = {}
        if unit:
            defaults["unit"] = unit
        if vmax is not None:
            defaults["max"] = vmax
        if vmin is not None:
            defaults["min"] = vmin
        if thresholds:
            defaults["thresholds"] = {"mode": "absolute", "steps": [
                {"color": c, "value": v} for c, v in thresholds]}
            defaults["color"] = {"mode": "thresholds"}
        panel = {
            "id": self.next_id, "type": kind, "title": title, "datasource": ds,
            "gridPos": self._place(w, h),
            "targets": [dict(t, refId=chr(65 + i), datasource=ds) for i, t in enumerate(targets)],
            "fieldConfig": {"defaults": defaults, "overrides": overrides or []},
            "options": options or {},
        }
        if desc:
            panel["description"] = desc
        self.panels.append(panel)
        self.next_id += 1

    def stat(self, title, expr, **kw):
        kw.setdefault("w", 4)
        kw.setdefault("h", 4)
        kw.setdefault("options", {"reduceOptions": {"calcs": ["lastNotNull"]},
                                  "colorMode": "background", "graphMode": "none"})
        self.add("stat", title, [{"expr": expr, "instant": True}], **kw)

    def graph(self, title, queries, **kw):
        kw.setdefault("options", {"legend": {"displayMode": "table", "placement": "bottom",
                                             "calcs": ["lastNotNull", "max"]},
                                  "tooltip": {"mode": "multi", "sort": "desc"}})
        self.add("timeseries", title,
                 [{"expr": e, "legendFormat": legend} for e, legend in queries], **kw)

    def table(self, title, expr, value="Value", **kw):
        kw.setdefault("options", {"showHeader": True})
        self.add("table", title, [{"expr": expr, "instant": True, "format": "table"}], **kw)
        # Prometheus adds a timestamp column to every instant query: hide it.
        self.panels[-1]["transformations"] = [{"id": "organize", "options": {
            "excludeByName": {"Time": True}, "renameByName": {"Value": value}}}]

    def logs(self, title, expr, **kw):
        kw.setdefault("w", 24)
        kw.setdefault("h", 12)
        self.add("logs", title, [{"expr": expr}], ds=LOKI,
                 options={"showTime": True, "wrapLogMessage": True, "sortOrder": "Descending",
                          "enableLogDetails": True, "dedupStrategy": "none"}, **kw)

    def save(self, name):
        path = OUT / name
        path.write_text(json.dumps(self.doc, indent=2) + "\n")
        print(f"wrote {path.relative_to(OUT.parent.parent.parent)} ({len(self.panels)} panels)")


GOOD_BAD = [("green", None), ("red", 1)]
FS = 'fstype!~"tmpfs|overlay|squashfs|ramfs",mountpoint!~"/run.*|/var/lib/kubelet/.*|/etc/.*"'


def cluster_overview():
    b = Board("cluster-overview", "Cluster overview", ["platform", "kubernetes"])
    b.row("Is anything wrong right now?")
    b.stat("Nodes ready", 'sum(kube_node_status_condition{condition="Ready",status="true"})',
           thresholds=[("red", None), ("green", 1)])
    b.stat("Nodes not ready", 'sum(kube_node_status_condition{condition="Ready",status="true"} == bool 0)',
           thresholds=GOOD_BAD)
    b.stat("Alerts firing", 'count(ALERTS{alertstate="firing",alertname!="Watchdog"}) or vector(0)',
           thresholds=GOOD_BAD, desc="Watchdog is left out: it always fires by design.")
    b.stat("Pods not running", 'sum(kube_pod_status_phase{phase=~"Pending|Failed|Unknown"}) or vector(0)',
           thresholds=GOOD_BAD)
    b.stat("Restarts, last hour", 'sum(increase(kube_pod_container_status_restarts_total[1h])) or vector(0)',
           thresholds=[("green", None), ("orange", 3), ("red", 10)])
    b.stat("Pods running", 'sum(kube_pod_status_phase{phase="Running"})',
           thresholds=[("blue", None)])

    b.row("Nodes")
    b.graph("CPU used", [('(1 - avg by (instance) (rate(node_cpu_seconds_total{mode="idle"}[5m]))) * 100',
                          "{{instance}}")], unit="percent", vmin=0, vmax=100)
    b.graph("Memory used", [("(1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes) * 100",
                             "{{instance}}")], unit="percent", vmin=0, vmax=100)
    b.graph("Disk used", [(f"(1 - node_filesystem_avail_bytes{{{FS}}} / node_filesystem_size_bytes{{{FS}}}) * 100",
                           "{{instance}} {{mountpoint}}")], unit="percent", vmin=0, vmax=100)
    b.graph("Load (1 minute) per CPU",
            [('node_load1 / on (instance) count by (instance) (node_cpu_seconds_total{mode="idle"})',
              "{{instance}}")],
            desc="Above 1 means work is waiting for a CPU.")
    b.graph("Network traffic",
            [('sum by (instance) (rate(node_network_receive_bytes_total{device!~"lo|veth.*|cni.*|flannel.*"}[5m]))', "in {{instance}}"),
             ('- sum by (instance) (rate(node_network_transmit_bytes_total{device!~"lo|veth.*|cni.*|flannel.*"}[5m]))', "out {{instance}}")],
            unit="Bps")
    b.graph("Disk I/O time", [('rate(node_disk_io_time_seconds_total{device!~"loop.*|dm-.*"}[5m]) * 100',
                               "{{instance}} {{device}}")], unit="percent",
            desc="Share of time the disk was busy. Near 100% the disk is the bottleneck.")

    b.row("Workloads")
    b.graph("CPU by namespace",
            [('sum by (namespace) (rate(container_cpu_usage_seconds_total{container!=""}[5m]))', "{{namespace}}")],
            unit="cores", w=12)
    b.graph("Memory by namespace",
            [('sum by (namespace) (container_memory_working_set_bytes{container!=""})', "{{namespace}}")],
            unit="bytes", w=12)
    b.table("Containers that restarted in the last 24 hours",
            'sort_desc(sum by (namespace, pod, container) (increase(kube_pod_container_status_restarts_total[24h])) > 0)',
            value="Restarts", w=12, h=9)
    b.table("Volumes, percent used",
            'sort_desc(max by (namespace, persistentvolumeclaim) '
            '((1 - kubelet_volume_stats_available_bytes / kubelet_volume_stats_capacity_bytes) * 100))',
            value="Used", w=12, h=9, unit="percent")
    b.save("cluster-overview.json")


def gitops_and_ingress():
    b = Board("gitops-ingress-certs", "GitOps, ingress and certificates", ["platform", "gitops"])
    b.row("Argo CD")
    b.stat("Applications", "count(argocd_app_info)", thresholds=[("blue", None)])
    b.stat("Out of sync", 'count(argocd_app_info{sync_status!="Synced"}) or vector(0)',
           thresholds=[("green", None), ("orange", 1)])
    b.stat("Not healthy", 'count(argocd_app_info{health_status!="Healthy"}) or vector(0)',
           thresholds=GOOD_BAD)
    b.stat("Syncs, last 24h", "round(sum(increase(argocd_app_sync_total[24h]))) or vector(0)",
           thresholds=[("blue", None)])
    b.stat("Failed syncs, last 24h",
           'round(sum(increase(argocd_app_sync_total{phase=~"Error|Failed"}[24h]))) or vector(0)',
           thresholds=GOOD_BAD)
    b.stat("Certificates not ready",
           'count(certmanager_certificate_ready_status{condition="False"} == 1) or vector(0)',
           thresholds=GOOD_BAD)
    b.table("Application state", "sum by (name, dest_namespace, sync_status, health_status) (argocd_app_info)",
            value="Count", w=12, h=10)
    b.graph("Sync activity", [("sum by (name, phase) (increase(argocd_app_sync_total[10m]))",
                               "{{name}} {{phase}}")], w=12, h=10)

    b.row("Certificates")
    b.table("Days until each certificate expires",
            "sort(min by (namespace, name) "
            "((certmanager_certificate_expiration_timestamp_seconds - time()) / 86400))",
            value="Days left", w=12, h=8, unit="d",
            desc="cert-manager renews at two thirds of the lifetime. A low number means renewal is failing.")
    b.graph("Days left", [("(certmanager_certificate_expiration_timestamp_seconds - time()) / 86400",
                           "{{namespace}}/{{name}}")], w=12, h=8, unit="d")

    b.row("Ingress (Traefik)")
    b.graph("Requests per second by service",
            [("sum by (service) (rate(traefik_service_requests_total[5m]))", "{{service}}")],
            unit="reqps")
    b.graph("Share of 5xx answers",
            [('sum by (service) (rate(traefik_service_requests_total{code=~"5.."}[5m])) '
              "/ sum by (service) (rate(traefik_service_requests_total[5m])) * 100", "{{service}}")],
            unit="percent", vmin=0)
    b.graph("Response time, 95th percentile",
            [("histogram_quantile(0.95, sum by (service, le) "
              "(rate(traefik_service_request_duration_seconds_bucket[5m])))", "{{service}}")],
            unit="s")
    b.save("gitops-ingress-certs.json")


def logs():
    ns = {"name": "namespace", "label": "Namespace", "type": "query", "datasource": LOKI,
          "query": {"type": 1, "label": "namespace", "stream": ""}, "refresh": 2,
          "includeAll": True, "multi": True, "allValue": ".+", "current": {"text": "All", "value": "$__all"}}
    search = {"name": "search", "label": "Contains", "type": "textbox", "query": "", "current": {"text": "", "value": ""}}
    b = Board("logs", "Logs", ["platform", "logs"], variables=[ns, search])
    b.row("Volume")
    b.add("timeseries", "Log lines per second by namespace",
          [{"expr": 'sum by (namespace) (rate({namespace=~"$namespace"}[$__auto]))', "legendFormat": "{{namespace}}"}],
          ds=LOKI, w=12, h=8, options={"legend": {"displayMode": "table", "placement": "right", "calcs": ["sum"]}})
    b.add("timeseries", "Error and warning lines per second",
          [{"expr": 'sum by (namespace, level) (rate({namespace=~"$namespace", level=~"error|fatal|warn|warning"}[$__auto]))',
            "legendFormat": "{{namespace}} {{level}}"}],
          ds=LOKI, w=12, h=8, options={"legend": {"displayMode": "table", "placement": "right", "calcs": ["sum"]}})
    b.row("Lines")
    b.logs("Errors", '{namespace=~"$namespace", level=~"error|fatal"} |= "$search"', h=9)
    b.logs("Alert notifications delivered by Alertmanager",
           '{namespace="monitoring", app="alert-sink"} |= "alertname"', h=7,
           desc="Every notification Alertmanager sends is logged by the alert sink.")
    b.logs("All lines", '{namespace=~"$namespace"} |= "$search"', h=14)
    b.save("logs.json")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    cluster_overview()
    gitops_and_ingress()
    logs()
