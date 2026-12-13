# Runbook: rollback a bad deploy

```bash
argocd app history <app>                 # find previous revision
argocd app rollback <app> <revision-id>  # instant revert
```

Canary path (preferred): abort the rollout instead of rolling back —
```bash
kubectl argo rollouts abort <rollout> -n <ns>   # stable keeps 100% traffic
```
Then fix forward with a new image tag; never `kubectl edit` a live resource.
