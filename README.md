# k8s-monitoring-stack

[![ci](https://github.com/mexhi-byte/k8s-monitoring-stack/actions/workflows/ci.yml/badge.svg)](https://github.com/mexhi-byte/k8s-monitoring-stack/actions/workflows/ci.yml)

Monitoring for a small Kubernetes cluster: metrics, logs, dashboards and
alerts, all kept as code.

| Part | Tool | Configured in |
|---|---|---|
| Metrics | Prometheus (kube-prometheus-stack) | `values/kube-prometheus-stack.yaml` |
| Dashboards | Grafana | `charts/monitoring-extras/dashboards/` |
| Logs | Loki, collected by Grafana Alloy | `values/loki.yaml`, `values/alloy.yaml` |
| Alert rules | Prometheus rules, unit-tested | `charts/monitoring-extras/rules/`, `tests/` |
| Alert routing | Alertmanager | `values/kube-prometheus-stack.yaml` |
| What to do when it fires | Runbook | [`RUNBOOK.md`](RUNBOOK.md) |

It is deployed by Argo CD from
[k3s-gitops-platform](https://github.com/mexhi-byte/k3s-gitops-platform),
and it also installs with plain Helm (see below).

![Cluster overview dashboard](docs/grafana-cluster-overview.png)

## What is in it

**Three dashboards**, written for the questions asked during an incident:

- *Cluster overview*: is anything wrong right now, then nodes, then workloads.
- *GitOps, ingress and certificates*: Argo CD sync and health, days until each
  certificate expires, request rate, error share and response time per service.
- *Logs*: volume and errors per namespace, search, and the alert notifications
  that were delivered.

**18 alert rules** in four groups: nodes, workloads, platform (Argo CD,
certificates, ingress) and logging. Each one has a severity, a `for:` delay
so a short blip does not page anyone, and a `runbook_url` that opens the
right section of [`RUNBOOK.md`](RUNBOOK.md).

**Alert routing** by severity, with inhibit rules so a node that is down
produces one notification, not one for every pod that was on it.

**An alert sink**: a small webhook inside the cluster that logs every
notification Alertmanager sends. The whole path can be tested without a Slack
or pager account, and the delivered alerts are searchable in Loki. Swap the
receiver for a real channel and the routing stays the same.

## Alert rules are tested

Rules are code, so they have unit tests. `promtool` feeds each rule a made-up
time series and checks which alerts fire and when:

    $ promtool test rules tests/*.yaml
    Processing test file: tests/nodes_test.yaml
      SUCCESS
    Processing test file: tests/platform_test.yaml
      SUCCESS
    Processing test file: tests/workloads_test.yaml
      SUCCESS

The tests cover the cases that are easy to get wrong, for example:

- `DeploymentDown` must not fire for a deployment scaled to zero on purpose.
- `IngressHighErrorRate` needs real traffic: one failed request in five
  minutes is 100% errors and still not worth a page.
- `NodeDiskAlmostFull` ignores tmpfs.
- `CertificateExpiresSoon` fires at 10 days left and stays quiet at 60.

CI runs these tests, checks that every alert has a runbook section, validates
the chart against the Kubernetes API schemas, and renders the values with the
pinned upstream chart versions.

## Proven end to end

On a three-node k3s cluster, a deployment with an image that does not exist
was created on purpose:

1. Prometheus marked `DeploymentDown` as pending, and as firing after 5 minutes.
2. Alertmanager routed it by `severity: critical` to the sink.
3. The sink logged the notification, Alloy shipped that log line to Loki.
4. The notification showed up in the *Logs* dashboard, with the link to the
   runbook section.

All 37 scrape targets were up, including Argo CD, cert-manager, Traefik, Loki
and the demo application.

![GitOps, ingress and certificates dashboard](docs/grafana-gitops-ingress-certs.png)

## Layout

    values/                        settings for the three upstream charts
    charts/monitoring-extras/      own chart: dashboards, rules, alert sink
      dashboards/*.json            one file = one dashboard
      rules/*.yaml                 plain Prometheus rule files
    tests/                         promtool unit tests for the rules
    scripts/build_dashboards.py    generates the dashboard JSON
    scripts/check_runbook.py       every alert must have a runbook section
    RUNBOOK.md                     what to do for each alert

The values files hold nothing that belongs to one cluster. Ingress host names
and the TLS issuer are added by the cluster repository on top of them.

The rule files stay in plain Prometheus format. The chart wraps each file in
a `PrometheusRule`, so the same file is used by `promtool` and by the cluster.
Dashboards work the same way: drop a JSON file in `dashboards/` and the chart
turns it into a ConfigMap that Grafana loads.

## Install without Argo CD

    kubectl create namespace monitoring
    kubectl -n monitoring create secret generic grafana-admin \
      --from-literal=admin-user=admin \
      --from-literal=admin-password="$(openssl rand -base64 24)"

    helm upgrade --install kube-prometheus-stack kube-prometheus-stack \
      --repo https://prometheus-community.github.io/helm-charts --version 96.14.1 \
      -n monitoring -f values/kube-prometheus-stack.yaml
    helm upgrade --install loki loki \
      --repo https://grafana-community.github.io/helm-charts --version 22.8.2 \
      -n monitoring -f values/loki.yaml
    helm upgrade --install alloy alloy \
      --repo https://grafana.github.io/helm-charts --version 1.17.0 \
      -n monitoring -f values/alloy.yaml
    helm upgrade --install monitoring-extras charts/monitoring-extras -n monitoring

Grafana: `kubectl -n monitoring port-forward svc/kube-prometheus-stack-grafana 3000:80`

## Adding things

- **An alert**: add the rule to a file in `rules/`, a test in `tests/`, and a
  section in `RUNBOOK.md`. CI fails if the runbook section is missing.
- **A dashboard**: add it to `scripts/build_dashboards.py` and run the script,
  or export JSON from Grafana into `dashboards/`.
- **A real notification channel**: replace the `sink` receiver in
  `values/kube-prometheus-stack.yaml`. Keep the credential in a Secret and
  reference it with `api_url_file`, not in the values file.

## Limits

- Loki runs as one replica with a local volume. Fine for a lab or a small
  cluster; for more, move to object storage.
- Prometheus keeps 7 days. There is no long-term storage.
- The control-plane monitors are off because k3s runs the control plane as one
  process. On a kubeadm cluster, turn them back on.
