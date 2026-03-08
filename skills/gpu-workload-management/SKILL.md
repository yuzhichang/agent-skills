---
name: gpu-workload-management
description: Comprehensive GPU workload management including CUDA version compatibility for deep learning frameworks (PyTorch, PaddlePaddle, TensorRT) and Kubernetes GPU virtualization with HAMi VGPU. Use when working with GPU-accelerated workloads (OCR, DLA, TSR, deep learning), encountering version conflicts, deploying GPU workloads on Kubernetes, or needing GPU virtualization/scheduling.
---

# GPU Workload Management

## Overview

This skill covers two critical aspects of GPU workload management:

1. **CUDA Version Compatibility**: Ensuring compatible versions of Python, NVIDIA driver, CUDA, PaddlePaddle, TensorRT, PyTorch, and framework versions
2. **Kubernetes GPU Virtualization**: Using HAMi VGPU for efficient GPU resource management and scheduling in Kubernetes clusters

**Core principle:** Version compatibility must be verified UPFRONT, not discovered through trial and error. GPU virtualization should use standard Kubernetes patterns with HAMi middleware.

---

# Part 1: CUDA Version Compatibility

## When to Use

**Use when:**
- Setting up GPU-accelerated services (OCR, DLA, TSR, inference)
- Seeing errors like "CUDA driver version insufficient for CUDA runtime version"
- Encountering "no matching distribution" for Python/CUDA packages
- Building Docker images with GPU support
- Upgrading any component in GPU stack

**Symptoms of version mismatch:**
- `torch.cuda.is_available()` returns `False`
- "CUDA driver version is insufficient for CUDA runtime version"
- "no kernel image is available for execution on the device"
- Import errors for CUDA packages
- Silent failures or crashes when calling GPU functions

## Quick Reference: Compatibility Constraints

| Constraint | Rule | Example |
|------------|------|---------|
| **NVIDIA Driver → CUDA Runtime** | Driver ≥ CUDA runtime | Driver 535 → CUDA 12.2, Driver 570 → CUDA 12.8 |
| **CUDA Runtime → Frameworks** | Framework built for CUDA runtime | PyTorch with CUDA 12.8 needs CUDA 12.8 runtime |
| **Python → PyTorch** | PyTorch has specific Python support | torch==2.0.1 only supports Python 3.8-3.11 |
| **TensorRT → CUDA** | TensorRT built for specific CUDA version | TensorRT 10.8.0 for CUDA 12.8 |
| **PaddlePaddle GPU → CUDA** | Wheel must match CUDA version | paddlepaddle cu128 for CUDA 12.8 |

## Package Index Strategy: --index-url vs --extra-index-url

**Critical distinction for GPU packages:**

| Option | Behavior | Use When |
|--------|----------|----------|
| `--index-url URL` | Replace PyPI, search ONLY at URL | Repository has all dependencies (PyTorch) |
| `--extra-index-url URL` | Add URL to PyPI, search both | Repository has only the package itself (PaddlePaddle) |

**Why the difference?**
- **PyTorch wheel repository**: Contains ALL dependencies → standalone → use `--index-url`
- **PaddlePaddle wheel repository**: Contains ONLY paddlepaddle → needs PyPI for deps → use `--extra-index-url`

**Note: `uv pip` vs `pip`**
- `uv pip` fully supports `--index-url` and `--extra-index-url` (same behavior as pip)
- `uv` also has newer options: `--default-index` and `--index`, but old options work fine
- This skill uses pip-compatible options that work with both `pip` and `uv pip`

## Version Discovery Workflow

### Step 1: Start from Hardware/Driver (Bottom-Up)

```bash
# Check installed NVIDIA driver version
nvidia-smi
# Look for: "Driver Version: 570.86.15"

# Check maximum CUDA version supported by driver
# In nvidia-smi output: "CUDA Version: 12.8"
# This is MAXIMUM supported, not installed version
```

**Critical:** Never install CUDA runtime newer than driver's maximum.

### Step 2: Fix CUDA Runtime Version

```bash
# Check installed CUDA runtime (if any)
nvcc --version  # May not be installed in container

# In Docker: Use base image with matching CUDA
FROM nvidia/cuda:12.8.0-cudnn-runtime-ubuntu24.04
#                    ^^^^^^ Match this to your driver
```

### Step 3: Find Compatible Framework Versions

**PyTorch:**
```bash
# Check Python version compatibility
python --version  # e.g., Python 3.11.14

# PyTorch 2.0.1 ONLY supports Python 3.8-3.11
# Python 3.12 WILL NOT WORK with torch==2.0.1

# CRITICAL: PyTorch GPU and CPU versions are in DIFFERENT locations
# CPU version (default): pip install torch → gets CPU-only from PyPI
# GPU version: MUST use PyTorch's wheel repository

# Install PyTorch GPU version with matching CUDA
# See: https://pytorch.org/get-started/locally/
pip install torch==2.0.1 --index-url https://download.pytorch.org/whl/cu128
#                                                          ^^^^^ Match CUDA runtime
# Note: Using --index-url (not --extra-index-url) because PyTorch repo is standalone
```

**PaddlePaddle GPU:**
```bash
# CRITICAL: PaddlePaddle GPU wheels are NOT on PyPI
# They are ONLY available at Baidu's wheel repository: paddle-whl.bj.bcebos.com

# CPU version: Available on PyPI as "paddlepaddle"
# GPU version: NOT on PyPI, must use Baidu's wheel repository

# Package naming (both CPU and GPU use same name):
# - CPU: paddlepaddle (from PyPI)
# - GPU: paddlepaddle (from paddle-whl.bj.bcebos.com) NOT "paddlepaddle-gpu"

# CUDA 12.8 + Python 3.10/3.11/3.12:
pip install paddlepaddle==3.2.0 --extra-index-url https://paddle-whl.bj.bcebos.com/stable/cu128/
#                                                                ^^^^^ Match CUDA runtime

# CRITICAL points:
# 1. PaddlePaddle GPU wheels are NOT on pypi.org
# 2. Package name is "paddlepaddle" NOT "paddlepaddle-gpu"
# 3. GPU version is selected by the index URL, not package name
# 4. Using --index-url instead of --extra-index-url will FAIL
#    (PyPI will be searched first and won't find GPU version)
```

**TensorRT:**
```bash
# TensorRT packages are specific to CUDA version AND OS
# TensorRT 10.8.0 for CUDA 12.8 on Ubuntu 24.04:
wget https://developer.nvidia.com/downloads/compute/machine-learning/tensorrt/10.8.0/local_repo/nv-tensorrt-local-repo-ubuntu2404-10.8.0-cuda-12.8_1.0-1_amd64.deb
#                                                                                      ^^^^^^^^^^^^ OS version
#                                                                                                  ^^^^^^^^^^^^^^^ CUDA version

# MUST match base image OS
# Ubuntu 22.04 base? Use ubuntu2204 TensorRT package
# Ubuntu 24.04 base? Use ubuntu2404 TensorRT package
```

### Step 4: Verify Python Compatibility

```bash
# Check framework Python requirements BEFORE setting Python version

# PyTorch 2.0.1 → Python 3.8-3.11 ONLY
# Python 3.12 INCOMPATIBLE

# YOLOv10 requires torch==2.0.1 → requires Python 3.11 or earlier

# Solution: Use Python 3.11 for entire stack
python3.11 --version  # Good: 3.11.x
```

### Step 5: Verify Installation

```python
import torch
import paddle
import tensorrt as trt

print(f"PyTorch: {torch.__version__}")
print(f"PyTorch CUDA available: {torch.cuda.is_available()}")
print(f"PyTorch CUDA version: {torch.version.cuda}")
print(f"TensorRT: {trt.__version__}")
print(f"PaddlePaddle: {paddle.__version__}")
print(f"Paddle CUDA available: {paddle.device.is_compiled_with_cuda()}")

# Test GPU access
print(f"PyTorch GPU count: {torch.cuda.device_count()}")
print(f"CUDA devices: {torch.cuda.device_count()}")
```

## Common Mistakes

### Mistake 1: Installing CUDA Runtime Newer Than Driver

```bash
# Driver 535 (max CUDA 12.2)
# Installing CUDA 12.8 runtime
docker build --build-arg CUDA_VERSION=12.8

# Result: "CUDA driver version insufficient"
# Fix: Use CUDA 12.2 or upgrade driver
```

### Mistake 2: Python Version Incompatibility

```bash
# torch==2.0.1 ONLY supports Python 3.8-3.11
python3.12 -m pip install torch==2.0.1
# Error: "no matching distribution" or runtime failures

# Fix: Use Python 3.11
python3.11 -m pip install torch==2.0.1
```

### Mistake 3: Wrong TensorRT Package for Base Image

```dockerfile
# Ubuntu 24.04 base image
FROM nvidia/cuda:12.8.0-cudnn-runtime-ubuntu24.04

# Installing TensorRT for Ubuntu 22.04
RUN wget nv-tensorrt-local-repo-ubuntu2204-10.8.0-cuda-12.8_1.0-1_amd64.deb

# Result: Dependency conflicts, installation failures
# Fix: Use ubuntu2404 TensorRT package
RUN wget nv-tensorrt-local-repo-ubuntu2404-10.8.0-cuda-12.8_1.0-1_amd64.deb
```

### Mistake 4: PaddlePaddle GPU Package Name

```bash
# WRONG: Package doesn't exist
pip install paddlepaddle-gpu==3.2.0

# WRONG: Wrong index URL strategy
pip install paddlepaddle-gpu==3.2.0 --index-url https://paddle-whl.bj.bcebos.com/stable/cu128/

# CORRECT: Use paddlepaddle name with extra-index-url
pip install paddlepaddle==3.2.0 --extra-index-url https://paddle-whl.bj.bcebos.com/stable/cu128/
```

### Mistake 5: Mixing Package Sources

```dockerfile
# pyproject.toml has PyPI as default index
# Then install PaddlePaddle from Baidu's wheel
RUN uv pip install paddlepaddle==3.2.0 --extra-index-url https://paddle-whl.bj.bcebos.com/stable/cu128/

# Result: uv finds wrong version from PyPI first
# Fix: Use --index-strategy or direct wheel URL
RUN uv pip install https://paddle-whl.bj.bcebos.com/stable/cu128/paddlepaddle_gpu/paddlepaddle-3.2.0-cp311-cp311-linux_x86_64.whl
```

## Real-World Impact

**Session case study:** Building DeepDoc unified server with DLA, OCR, TSR

**Failed attempts:**
- Used Python 3.12 → YOLOv10's torch==2.0.1 incompatible
- Used Ubuntu 22.04 base → TensorRT 10.8.0 package mismatch
- Used paddlepaddle-gpu package name → doesn't exist in wheel index
- Installed CUDA 12.8 with Driver 535 → version insufficient error

**Working stack:**
- NVIDIA Driver: 570.86.15 (supports CUDA 12.8)
- CUDA Runtime: 12.8
- Python: 3.11.14
- PyTorch: 2.0.1 with CUDA 12.8
- PaddlePaddle: 3.2.0 (GPU) with CUDA 12.8 (cu128)
- TensorRT: 10.8.0 for CUDA 12.8, Ubuntu 24.04
- Base Image: nvidia/cuda:12.8.0-cudnn-runtime-ubuntu24.04

**Lesson:** Start from driver → fix CUDA runtime → find matching framework versions → verify Python compatibility.

## Dependency Verification Checklist

- [ ] Checked NVIDIA driver version with `nvidia-smi`
- [ ] Verified CUDA runtime ≤ driver's maximum supported version
- [ ] Matched TensorRT package to CUDA version AND OS version
- [ ] Verified Python version compatible with all frameworks
- [ ] Installed PyTorch with matching CUDA version
- [ ] Installed PaddlePaddle using correct package name and index URL
- [ ] Tested `torch.cuda.is_available()` returns `True`
- [ ] Tested actual GPU inference (not just imports)

## Red Flags - STOP and Verify

- "CUDA driver version insufficient for CUDA runtime version"
- "no matching distribution found" for CUDA package
- PyTorch, TensorRT, or PaddlePaddle import failures
- `torch.cuda.is_available()` returns `False`
- Python version newer than framework supports
- TensorRT OS version doesn't match base image
- Using paddlepaddle-gpu package name

**All of these mean: Stop and verify your version stack.**

---

# Part 2: Kubernetes GPU Virtualization with HAMi

## Overview

HAMi (Heterogeneous AI Computing Middleware, v2.3.0+) is the recommended solution for GPU virtualization in Kubernetes. It provides:

- ✅ **Standard Kubernetes scheduler integration** (no need for custom scheduler)
- ✅ **HAMi-native resource types** (no Volcano dependency required)
- ✅ **Strong GPU isolation** (compute and memory)
- ✅ **Multi-vendor support** (NVIDIA, Ascend, Hygon, Cambrian)

## Architecture

### HAMi Components

1. **HAMi Device Plugin** (`hami-device-plugin`)
   - Manages GPU devices and reports VGPU resources
   - Running on GPU nodes (`nodeSelector: gpu=true`)

2. **HAMi Scheduler** (`hami-scheduler`)
   - Contains **kube-scheduler** + **vgpu-scheduler-extender**
   - Acts as a scheduler extender for default scheduler
   - Provides webhook service for Pod mutation

3. **HAMi Webhook** (`hami-webhook`)
   - MutatingWebhookConfiguration
   - Automatically injects VGPU configuration into Pods
   - Path: `/webhook` on port 443

### How It Works

```
┌─────────────────────────────────────────────────┐
│  Pod Creation (default-scheduler)               │
└────────────────┬────────────────────────────────┘
                 │
                 ▼
┌─────────────────────────────────────────────────┐
│  HAMi Mutating Webhook                          │
│  - Injects VGPU configuration                   │
│  - Modifies Pod resource requests               │
└────────────────┬────────────────────────────────┘
                 │
                 ▼
┌─────────────────────────────────────────────────┐
│  Scheduler Extender                             │
│  - Extends default scheduler                    │
│  - Evaluates VGPU resource allocation           │
│  - Binds Pod to GPU node                        │
└────────────────┬────────────────────────────────┘
                 │
                 ▼
┌─────────────────────────────────────────────────┐
│  HAMi Device Plugin                             │
│  - Manages GPU devices                          │
│  - Reports VGPU resources to kubelet            │
└─────────────────────────────────────────────────┘
```

## VGPU Resource Types

### HAMi Native Resources (Recommended)

```yaml
resources:
  limits:
    hami.io/gpu: 1          # Number of VGPU instances
    hami.io/gpumem: 4000    # GPU memory in MB (optional)
    hami.io/gpucores: 30    # GPU cores percentage (optional)
```

### Volcano-Compatible Resources (Legacy Support)

```yaml
resources:
  limits:
    volcano.sh/gpu-num: "1"  # VGPU instance count
```

**Note**: The Volcano-compatible resource is only for backward compatibility. HAMi v2.3.0 does not require Volcano scheduler.

## Usage Examples

### Option 1: Using Default Scheduler (Recommended)

```yaml
apiVersion: v1
kind: Pod
metadata:
  name: vgpu-test-default-scheduler
spec:
  # No schedulerName needed - uses default scheduler
  # HAMi webhook and scheduler extender handle VGPU allocation automatically
  containers:
  - name: gpu-container
    image: nvidia/cuda:11.8.0-base-ubuntu22.04
    command: ["nvidia-smi"]
    resources:
      limits:
        hami.io/gpu: 1          # Request 1 VGPU instance
        hami.io/gpumem: 4000    # Optional: Request 4GB GPU memory
        hami.io/gpucores: 30    # Optional: Request 30% GPU cores
  nodeSelector:
    gpu: "true"                 # Schedule to GPU nodes
```

### Option 2: Using HAMi Scheduler (Optional)

```yaml
apiVersion: v1
kind: Pod
metadata:
  name: vgpu-test-hami-scheduler
spec:
  schedulerName: hami-scheduler  # Explicitly use HAMi scheduler
  containers:
  - name: gpu-container
    image: nvidia/cuda:11.8.0-base-ubuntu22.04
    command: ["nvidia-smi"]
    resources:
      limits:
        hami.io/gpu: 1
  nodeSelector:
    gpu: "true"
```

### Option 3: Deployment Example

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: vgpu-deployment
spec:
  replicas: 3
  selector:
    matchLabels:
      app: vgpu-app
  template:
    metadata:
      labels:
        app: vgpu-app
    spec:
      # Uses default scheduler
      containers:
      - name: gpu-container
        image: nvidia/cuda:11.8.0-runtime-ubuntu22.04
        command: ["nvidia-smi"]
        resources:
          limits:
            hami.io/gpu: 1
            hami.io/gpumem: 4000
      nodeSelector:
        gpu: "true"
```

## Testing VGPU Functionality

### Test Pod (Default Scheduler)

```yaml
apiVersion: v1
kind: Pod
metadata:
  name: vgpu-test-default
spec:
  containers:
  - name: cuda-test
    image: nvidia/cuda:11.8.0-base-ubuntu22.04
    command: ["sleep", "3600"]
    resources:
      limits:
        hami.io/gpu: 1
        hami.io/gpumem: 4000
  nodeSelector:
    gpu: "true"
```

### Deploy and Verify

```bash
# Deploy test pod
kubectl apply -f vgpu-test-default.yaml

# Check pod status
kubectl get pod vgpu-test-default -o wide

# Check VGPU allocation
kubectl exec vgpu-test-default -- nvidia-smi

# Check pod resource allocation
kubectl describe pod vgpu-test-default | grep -A 10 "Limits"
```

## Why HAMi? Technical Analysis

### Executive Summary

**In short: Strongly recommend standardizing on HAMi.**

HAMi (Heterogeneous AI Computing Middleware, formerly Project-HAMi/vGPU-Scheduler) has indeed become a more mature and powerful superset compared to the original Volcano built-in or surrounding simple VGPU solutions.

The following are detailed reasons supporting the unified use of HAMi, along with in-depth comparative analysis from a technical perspective:

### 1. Evolution of Core Positioning: From "Plugin" to "Middleware"

* **Original Volcano VGPU**: Typically refers to the basic Device Plugin provided early by the Volcano community or simple memory partitioning schemes. Its functionality is relatively simple, mainly working with the Volcano scheduler to complete the task of "sharing one GPU among multiple users."
* **HAMi**: Positioned as **Heterogeneous Computing Middleware**. It's not just a Device Plugin, but provides complete virtualization capabilities through the combination of Hook mechanism, Scheduler Extender, and Device Plugin.

**Conclusion**: HAMi specializes in "virtualization and isolation," while Volcano specializes in "batch scheduling." Unifying GPU virtualization responsibilities to HAMi and letting Volcano focus on scheduling is the most reasonable architectural decoupling.

### 2. Superior Technical Capabilities

HAMi is at a completely different level in technical depth compared to traditional Volcano VGPU solutions:

| Feature | Original Volcano/Basic VGPU | HAMi (v2.3.0+) | Core Difference |
| --- | --- | --- | --- |
| **Compute Isolation (Core Limits)** | **Weak/None**. Usually only limits memory, compute is entirely contention-based. | **Strong**. Supports fixed compute limits (e.g., only 20% compute), implemented by controlling CUDA kernel launch frequency or MPS. | **This is the key pain point**. Prevents small tasks from occupying entire GPU compute. |
| **Memory Isolation** | **Soft isolation**. Mostly based on environment variables or simple pre-deduction. | **Hard isolation**. Strictly limits memory usage by intercepting CUDA API (LD_PRELOAD), supports virtual memory (oversubscription). | HAMi can prevent OOM-induced cascading failures. |
| **Heterogeneous Support** | Primarily for NVIDIA GPU. | **Full-platform**. Supports NVIDIA, Ascend (Huawei), Hygon, Cambrian, etc. | In the wave of domestic chips, HAMi's versatility is irreplaceable. |
| **Multi-card/Fragmentation** | Weak. | **Strong**. Supports intra-node GPU topology awareness, cross-NUMA optimization. | Essential for high-performance training scenarios. |
| **QoS Guarantee** | None. | Supports task mixing with different priorities (high-priority tasks preempt compute). | Suitable for inference and training mixed scenarios. |

### 3. Relationship with Volcano: Complementary, Not Replacement

Many people mistakenly think "using HAMi means no need for Volcano," or "HAMi has swallowed Volcano." This is not the case.

* **HAMi's Role**: It's an **executor**. It tells K8s "how many virtual GPUs and how much memory I have," and is responsible for injecting interception libraries at container startup to limit process resources.
* **Volcano's Role**: It remains the **decision-maker**. The Volcano scheduler reads the extended resource view reported by HAMi to decide "which machine's which virtual slice this Pod should be scheduled to."

**HAMi v2.3.0's "integration" means**: HAMi has deeply adapted to Volcano's scheduling interface. You can use Volcano as the Scheduler while using HAMi as the Device Manager, and the two work seamlessly together.

### 4. Why Migrate Now?

1. **Unified Tech Stack**: After v2.3.0, HAMi's stability has significantly improved. Maintaining one HAMi system can manage both NVIDIA and domestic chips, with much lower operational costs than maintaining multiple different Device Plugins.
2. **Avoid "Noisy Neighbors"**: The biggest pain point of the original VGPU solution is the inability to limit compute. A small script with `while(true)` can max out the entire GPU's compute, causing other tasks on the same card to stutter. HAMi's compute isolation solves this problem.
3. **Community Activity**: HAMi is currently a CNCF Sandbox project with extremely high activity and fast Issue response; while old simple VGPU solutions are no longer actively maintained in many repositories.

### 5. Potential Risks and Considerations

While migration is recommended, two points need attention:

* **Configuration Complexity**: HAMi has more components (Device Plugin, Scheduler Extender, Webhook), deployment is more complex than a single DaemonSet plugin, and troubleshooting paths are longer.
* **Compatibility Testing**: Although v2.3.0 is very strong, if you're using extremely old versions of PyTorch or non-standard CUDA images, HAMi's dynamic library injection mechanism (Hook) may rarely have compatibility issues (usually very rare, but canary testing is recommended in production).

### Final Recommendation

**My recommendation: Fully embrace HAMi.**

If your cluster is still using scattered, old versions of Volcano VGPU solutions, now is the time to replace them with HAMi v2.3.0+. This is not just a feature upgrade, but also lays the foundation for future management of domestic computing power and implementation of large model inference/training mixing.

## Migration from Volcano VGPU

### Before (Volcano VGPU)

```yaml
spec:
  schedulerName: volcano-scheduler
  containers:
  - resources:
      limits:
        volcano.sh/gpu-num: "1"  # Volcano-specific resource
```

### After (HAMi - Standard Scheduler)

```yaml
spec:
  # No schedulerName needed
  containers:
  - resources:
      limits:
        hami.io/gpu: 1          # HAMi native resource
        hami.io/gpumem: 4000    # Explicit memory request
```

## Best Practices

1. **Use Default Scheduler**: Leverage HAMi's webhook and scheduler extender for seamless integration
2. **Specify GPU Memory**: Always set `hami.io/gpumem` for predictable memory allocation
3. **Use Node Selector**: Add `nodeSelector: gpu: "true"` to ensure GPU node placement
4. **Resource Requests**: Use `hami.io/gpu` for instance counting, not Volcano resources
5. **Monitor GPU Utilization**: Use HAMi monitoring tools to track VGPU usage

## Troubleshooting

### Pod Pending with Insufficient Resources

```bash
# Check available VGPU resources
kubectl describe node <gpu-node> | grep hami.io

# Check HAMi device plugin logs
kubectl logs -n kube-system -l app=hami-device-plugin --tail=50

# Check HAMi scheduler logs
kubectl logs -n kube-system -l app=hami-scheduler -c vgpu-scheduler-extender --tail=50
```

### Webhook Not Injecting VGPU Configuration

```bash
# Check webhook configuration
kubectl get mutatingwebhookconfiguration hami-webhook -o yaml

# Check webhook service endpoints
kubectl get endpoints -n kube-system hami-scheduler

# Check webhook server logs
kubectl logs -n kube-system -l app=hami-scheduler -c vgpu-scheduler-extender --tail=50
```

### GPU Devices Not Visible in Pod

```bash
# Verify NVIDIA device plugin on node
ls -la /var/lib/kubelet/device-plugins/ | grep nvidia

# Check HAMi device plugin socket
kubectl exec -n kube-system hami-device-plugin-xxx -- ls -la /var/lib/kubelet/device-plugins/

# Verify GPU availability on node
kubectl exec vgpu-test-pod -- nvidia-smi
```

## References

- [HAMi GitHub Repository](https://github.com/Project-HAMi/HAMi)
- [HAMi Documentation](https://project-hami.github.io/HAMi/)
- [Kubernetes Scheduler Extender](https://kubernetes.io/docs/reference/scheduling/config/#extender)
- [MutatingWebhookConfiguration](https://kubernetes.io/docs/reference/access-authn-authz/extensible-admission-controllers/)
- [PyTorch Installation](https://pytorch.org/get-started/locally/)
- [PaddlePaddle Installation](https://www.paddlepaddle.org.cn/install/quick)
- [TensorRT Documentation](https://docs.nvidia.com/deeplearning/tensorrt/)
