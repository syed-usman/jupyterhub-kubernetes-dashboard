# Troubleshooting

Start with two things:

- **The status lights** in the top-right of the page: *Kubernetes*, *Hub API*, *Hub metrics* and *metrics-server*. A red light means that source failed on the last poll; hover it to see the error. The rest of the page keeps working with whatever sources are up.
- **The logs:** `kubectl -n <namespace> logs deploy/jupyterhub-dashboard`. Add `LOG_LEVEL=DEBUG` through `extraEnv` for more detail.

`kubectl -n <namespace> get pods -l app.kubernetes.io/name=jupyterhub-dashboard` should show one pod, `1/1 Running`. The readiness probe (`/healthz`) stays at 503 until the first snapshot has been collected, which normally takes one poll.

## 404 on `/services/dashboard/`

The hub doesn't know about the service. Check that your Z2JH config has the `hub.services.dashboard` and `hub.loadRoles.dashboard` entries from [`examples/z2jh-config.yaml`](../examples/z2jh-config.yaml), and that you ran `helm upgrade` on the **hub** release afterwards. The key under `hub.services` must equal the chart's `hub.serviceName`.

## "Service Unavailable" or 503 from the proxy

The hub knows the service but can't reach the pod.

- The `url` under `hub.services.dashboard` must point at the dashboard's Service: `http://jupyterhub-dashboard:8000` by default. If you changed `fullnameOverride` or `service.port`, change the URL too.
- The dashboard must be in the **same namespace** as the hub.
- If you run a NetworkPolicy controller and route traffic through something other than the Z2JH proxy or autohttps (for example an ingress controller straight to the service), allow it with `networkPolicy.extraIngress`.

## The pod crash-loops or logs a token error

The token comes from the Z2JH `hub` Secret, key `hub.services.dashboard.apiToken`. Z2JH writes that key only when the service is registered in its config, so register the service and upgrade the hub first, then restart the dashboard:

```sh
kubectl -n <namespace> get secret hub -o jsonpath='{.data}' | tr ',' '\n' | grep services
kubectl -n <namespace> rollout restart deploy/jupyterhub-dashboard
```

If you manage the token yourself, point `hub.tokenSecret.name` and `.key` at it.

## "JupyterHub refused the login" (403)

The hub would not issue a token for this user. The user needs `access:services!service=dashboard`. Admins have it; for everyone else, add a role as shown in [Who can see it](../README.md#who-can-see-it).

## "You are not allowed to use this dashboard" (403)

JupyterHub allowed the login, but the user is not in the chart's `allowedUsers` or `allowedGroups`. These lists are checked at login only, and a session lasts up to 12 hours.

## "OAuth state mismatch; try again" (400)

The login started and finished in different browser sessions: a second tab, an expired state cookie, or cookies blocked for the hub's domain. Close extra tabs and open `/services/dashboard/` again.

## The login redirect goes to the wrong path

If your hub runs under a non-root `hub.baseUrl` (for example `/jupyter/`), the dashboard needs to know the hub's public path for the OAuth redirect. Set it through `extraEnv`:

```yaml
extraEnv:
  - name: JUPYTERHUB_BASE_URL_HUB
    value: /jupyter/hub/
```

The chart does not yet set the service prefix for a non-root base URL either; follow the project's issue tracker for full support.

## Everyone gets logged out after every Argo CD or Flux sync

The chart generates a cookie-signing secret with Helm's `lookup`, which returns nothing under `helm template`-based tools, so each sync makes a new secret and restarts the pod. Until the chart supports supplying your own secret, set one explicitly:

```yaml
extraEnv:
  - name: DASHBOARD_COOKIE_SECRET
    valueFrom:
      secretKeyRef: {name: my-dashboard-cookie, key: secret}
```

## Hub API light is red

- **Connection refused or timeout:** check `hub.apiUrl`. The default `http://hub:8081/hub/api` assumes the hub Service is called `hub` in the same namespace. With a `fullnameOverride` on the hub, or a non-root `hub.baseUrl`, adjust it.
- **403:** the service's role is missing scopes. It needs `list:users`, `read:users`, `read:servers` and `read:metrics`.
- **Z2JH NetworkPolicy:** the dashboard pod carries `hub.jupyter.org/network-access-hub: "true"`, which Z2JH's hub policy allows. If you replaced Z2JH's policies, allow the dashboard to reach the hub on port 8081.

## Hub metrics light is red

The dashboard reads `/hub/metrics` with its token. Check that the role has `read:metrics`, and that `hub.config.JupyterHub.authenticate_prometheus` hasn't been changed in a way that blocks token access. Only the spawn-time histogram and failure counts depend on it.

## metrics-server light is red, or there is no live CPU or memory usage

Install [metrics-server](https://github.com/kubernetes-sigs/metrics-server). Most managed clusters (GKE, EKS, AKS) already have it. On kind or other local clusters it usually needs `--kubelet-insecure-tls`. Everything else on the page works without it.

## Node panels are empty

The dashboard needs `rbac.clusterWide: true` (the default) to read nodes and node metrics. If your cluster policy forbids ClusterRoles, node panels stay empty and everything namespaced still works.

## A user server is missing from the list

The server list comes from the hub API. A user pod that the hub no longer tracks, for example after the hub lost its state or a stop failed, is not shown, although it still uses node capacity. Check with `kubectl -n <namespace> get pods -l component=singleuser-server`.

## Idle bars or "culled soon" warnings look wrong

Set the chart's `cullTimeout` to the same value as `cull.timeout` in your Z2JH config.

## The page says data is stale

The page warns when the last snapshot is more than a minute old. Look at the logs for errors from the Kubernetes or hub API; a slow or unreachable API server is the usual cause. Restarting the pod (`kubectl rollout restart deploy/jupyterhub-dashboard`) resumes collection.

## Local development: kube-proxy fails with "too many open files"

Running several kind nodes on Colima or Docker Desktop can exhaust the VM's inotify instances. Raise the limit inside the VM, for example on Colima:

```sh
colima ssh -- sudo sysctl -w fs.inotify.max_user_instances=512
```

Still stuck? [Open an issue](https://github.com/syed-usman/jupyterhub-kubernetes-dashboard/issues/new/choose) with your chart versions and the dashboard's logs.
