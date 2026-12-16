# Runtime enforcement of "verified source": CRI-O refuses to pull unsigned policy-docs-mcp images.
# Applied by run.sh only when COSIGN_PUB is set.
# VERIFY: ImagePolicy is config.openshift.io/v1 on OpenShift 4.20+ (v1alpha1 + TechPreviewNoUpgrade
# on 4.16-4.19); confirm the API version and that the scope matches the pull spec your pods use.
apiVersion: config.openshift.io/v1
kind: ImagePolicy
metadata:
  name: mcp-signed-images
  namespace: "${NS_AGENTS}"
spec:
  scopes:
    - image-registry.openshift-image-registry.svc:5000/${NS_AGENTS}/policy-docs-mcp
  policy:
    rootOfTrust:
      policyType: PublicKey
      publicKey:
        keyData: ${COSIGN_PUB_B64}
    signedIdentity:
      matchPolicy: RemapIdentity
      remapIdentity:
        prefix: image-registry.openshift-image-registry.svc:5000
        signedPrefix: ${PUBLIC_REGISTRY}
