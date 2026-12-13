# Runbook: GitOps drift detected

1. Check which app drifted: `kubectl -n argocd get applications -o wide | grep OutOfSync`
2. Inspect diff: `argocd app diff <app>`
3. If the drift is legitimate → the `drift-remediator` opens a PR within ~5 min.
   - dev/staging: auto-merged.
   - prod: review and merge manually.
4. If the drift is malicious/unauthorised → `argocd app sync <app>` to restore Git state,
   then review API server audit logs for the actor.
5. If it recurs, check for a second controller writing to the same resource.
