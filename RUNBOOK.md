# Runbook

What to do when an alert fires. Every alert links to its section here
through the `runbook_url` annotation, so the link in the notification
brings you straight to the right place.

Each section has the same three parts: what the alert means, how to
check, and how to fix. Commands assume `kubectl` access to the cluster.

Severity decides how fast to react:

| Severity | Meaning | React |
|---|---|---|
| critical | Users are affected now, or will be within the hour | Immediately |
| warning | Something is degrading and will become critical if ignored | Same working day |

## Nodes

### NodeDown

**Means:** Prometheus cannot reach node-exporter on a node for 5 minutes. Usually the whole machine is off or off the network.

**Check**

    kubectl get nodes -o wide
    ping <node-ip>
    ssh <node-ip> uptime

On Proxmox, look at the VM: `qm status <vmid>` and the console.

**Fix**

- VM stopped: start it (`qm start <vmid>`) and find out why it stopped (host reboot, out of memory on the host).
- VM running but unreachable: open the console, check the network interface and `journalctl -b -p err`.
- Only node-exporter is down (the node is `Ready`): `kubectl -n monitoring get pods -o wide | grep node-exporter` and delete the broken pod.

With three servers the cluster keeps working with one node down. Two nodes down means etcd has lost quorum: bring one back before doing anything else.

### NodeNotReady

**Means:** the kubelet stopped reporting to the API server. Kubernetes will move the pods after about 5 minutes.

**Check**

    kubectl describe node <node> | sed -n '/Conditions/,/Addresses/p'
    ssh <node-ip> 'systemctl status k3s; journalctl -u k3s -n 50 --no-pager'

**Fix**

- k3s service stopped or crash-looping: read the last log lines; restart with `systemctl restart k3s`.
- `DiskPressure` or `MemoryPressure` in the conditions: free the resource first (see NodeDiskAlmostFull, NodeMemoryHigh).
- Certificate or clock errors in the log: check the time on the node (`timedatectl`).

### NodeMemoryHigh

**Means:** less than 10% of memory available for 10 minutes. Next step is the kernel killing processes.

**Check**

    kubectl top nodes
    kubectl top pods -A --sort-by=memory | head -15

**Fix**

- One pod is far above its normal usage: it is probably leaking. Restart it (`kubectl rollout restart`) and open an issue for the owner.
- Usage is spread evenly: the node is too small for what runs on it. Add memory to the VM (`memory_mb` in Terraform) or add a node.
- Pods without memory limits make this worse: set limits.

### NodeCPUHigh

**Means:** CPU above 90% for 15 minutes.

**Check**

    kubectl top pods -A --sort-by=cpu | head -15

**Fix**

- A single pod uses most of it: check its logs for a loop or a stuck job; restart or scale it.
- Expected load: add CPU (`cores` in Terraform) or spread the pods with more nodes.
- No pod stands out: look on the node itself with `top`; something outside Kubernetes is busy.

### NodeDiskAlmostFull

**Means:** under 10% free on a filesystem. At 5% the kubelet evicts pods, and a full disk on a server node stops etcd.

**Check**

    ssh <node-ip> 'df -h; du -xh / --max-depth=2 2>/dev/null | sort -h | tail -15'

**Fix**

- Unused container images: `ssh <node-ip> 'k3s crictl rmi --prune'`.
- Logs: `journalctl --vacuum-size=200M`.
- Volumes under `/var/lib/rancher/k3s/storage`: a workload is storing more than planned. See VolumeAlmostFull.
- Still tight afterwards: grow the disk (`disk_gb` in Terraform, then `growpart` and `resize2fs` on the node).

### NodeDiskWillFillIn24h

**Means:** not full yet, but at the growth of the last 6 hours it will be within a day.

**Check:** same as NodeDiskAlmostFull, and look at the "Disk used" graph on the Cluster overview dashboard to see when the growth started.

**Fix:** find what started writing at that time (a new deployment, debug logging left on, a backup job) and stop or move it. You have time: fix the cause, do not only delete files.

## Workloads

### PodCrashLooping

**Means:** a container restarted more than 3 times in 15 minutes.

**Check**

    kubectl -n <namespace> describe pod <pod> | sed -n '/Last State/,/Ready/p'
    kubectl -n <namespace> logs <pod> -c <container> --previous

**Fix**

- Exit code 137 with reason `OOMKilled`: see ContainerOOMKilled.
- Application error in the previous log (bad config, missing secret, database not reachable): fix the cause. If it started right after a deployment, revert the commit and let Argo CD roll back.
- Failing liveness probe on a slow start: add or lengthen the startup probe.

### PodNotReady

**Means:** a pod has been Pending or Unknown for 15 minutes.

**Check**

    kubectl -n <namespace> describe pod <pod> | sed -n '/Events/,$p'

**Fix** (the event tells which one)

- `Insufficient cpu` / `memory`: no node has room. Lower the requests or add capacity.
- `ImagePullBackOff`: wrong image name or tag, or missing pull secret.
- `FailedMount` / unbound claim: the volume does not exist or sits on a node that is down (local-path volumes are tied to one node).
- `node(s) had untolerated taint`: a node is cordoned; `kubectl uncordon <node>` if that was left over from maintenance.

### ContainerOOMKilled

**Means:** a container went over its memory limit and was killed.

**Check**

    kubectl -n <namespace> top pod <pod> --containers
    kubectl -n <namespace> get pod <pod> -o jsonpath='{.spec.containers[*].resources}'

**Fix**

- Usage grows without end: a memory leak. Restarting buys time; the owner must fix it.
- Usage is stable but above the limit: the limit is too low. Raise it in the chart values.

### DeploymentReplicasMismatch

**Means:** a deployment has had fewer available replicas than wanted for 15 minutes. It still serves, with less capacity and no safety margin.

**Check**

    kubectl -n <namespace> rollout status deploy/<deployment>
    kubectl -n <namespace> get pods -l app.kubernetes.io/instance=<deployment>

**Fix:** find the pod that is not ready and follow PodCrashLooping or PodNotReady. A rollout stuck halfway is usually the new version failing its readiness probe: revert the change in git.

### DeploymentDown

**Means:** a deployment that should run has zero available replicas. Its users are affected now.

**Check**

    kubectl -n <namespace> get pods,events --sort-by=.lastTimestamp | tail -20

**Fix**

- Started after a change: revert the commit. Argo CD deploys the previous version within minutes; `argocd app sync <app>` makes it immediate.
- No recent change: look for what it depends on (database, secret, volume, node) and follow that alert first.

### VolumeAlmostFull

**Means:** a persistent volume is more than 85% full.

**Check**

    kubectl -n <namespace> exec <pod> -- df -h <mount-path>

**Fix**

- Prometheus or Loki volume: lower the retention (`retention`, `retentionSize`, `retention_period` in `values/`) or raise the volume size.
- Application data: clean up or grow the volume. `local-path` volumes cannot be resized in place: create a larger one and copy the data.

## GitOps

### ArgoAppOutOfSync

**Means:** the cluster has differed from git for 30 minutes.

**Check**

    kubectl -n argocd get applications
    argocd app diff <app>

**Fix**

- A sync error (invalid manifest, missing CRD, immutable field): the message is in `kubectl -n argocd describe application <app>`. Fix the manifest in git.
- A diff that comes back after every sync: something else changes the resource (an operator, an autoscaler, a manual `kubectl edit`). Remove the manual change, or tell Argo CD to ignore that field with `ignoreDifferences`.

### ArgoAppUnhealthy

**Means:** resources of an application are Degraded or Missing for 15 minutes.

**Check**

    argocd app get <app>
    kubectl -n argocd get application <app> -o jsonpath='{.status.resources[?(@.health.status!="Healthy")]}'

**Fix:** the output names the failing resource. Follow the workload alerts for it. If the last sync caused it, revert that commit.

## Certificates

### CertificateExpiresSoon

**Means:** a certificate has under 14 days left. cert-manager renews long before that, so renewal is failing.

**Check**

    kubectl get certificate -A
    kubectl -n <namespace> describe certificate <name>
    kubectl -n <namespace> get certificaterequest,order,challenge

**Fix**

- Issuer not ready: `kubectl describe clusterissuer <issuer>`. For the lab CA, check that the `lab-root-ca` secret still exists in `cert-manager`.
- ACME challenge failing (Let's Encrypt): DNS token expired or the record cannot be created; the challenge resource shows the reason.
- To force a new attempt: `cmctl renew <name> -n <namespace>`.

### CertificateNotReady

**Means:** cert-manager could not issue a certificate for 15 minutes. The ingress serves a default or expired certificate and browsers show a warning.

**Check and fix:** as CertificateExpiresSoon. Also check the cert-manager logs: `kubectl -n cert-manager logs deploy/cert-manager --tail=50`.

## Ingress

### IngressHighErrorRate

**Means:** more than 5% of requests to a service return 5xx for 10 minutes.

**Check**

- "Share of 5xx answers" on the GitOps, ingress and certificates dashboard: which service, since when.
- Logs of that service in the Logs dashboard, level error.

      kubectl -n <namespace> get pods
      kubectl -n traefik logs deploy/traefik --tail=50 | grep '"DownstreamStatus":5'

**Fix**

- 502 / 503 / 504 come from the ingress: no healthy backend. Follow DeploymentDown or DeploymentReplicasMismatch.
- 500 comes from the application: read its error logs; if it started with a deployment, revert it.

## Logging

### LogsNotArriving

**Means:** Loki has received nothing for 15 minutes. A running cluster always logs, so the pipeline is broken, and you are blind for other incidents.

**Check**

    kubectl -n monitoring get pods -l app.kubernetes.io/name=alloy -o wide
    kubectl -n monitoring logs ds/alloy --tail=30
    kubectl -n monitoring get pods -l app.kubernetes.io/name=loki

**Fix**

- Alloy cannot push (`connection refused`, 5xx): Loki is down or its volume is full (see VolumeAlmostFull).
- Alloy reports `429` rate limit: raise `ingestion_rate_mb` in `values/loki.yaml`, or find the pod that floods the logs.
- Alloy pods missing on some nodes: check the DaemonSet and the node taints.
