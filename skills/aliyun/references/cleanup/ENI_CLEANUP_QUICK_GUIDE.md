# ASK/ACK vSwitch 删除问题：快速指南

## 📋 问题总结

**现象**：`pulumi destroy` 失败，提示 vSwitch 有关联的 ENI

**原因**：ASK/ACK 集群删除后，ENI 清理需要 5-10 分钟（后台异步）

**解决**：等待或手动清理后重试

## ❌ 为什么 Timeout 无法解决

| 选项 | 为什么无效 |
|------|-----------|
| **加大 timeout 到 20 分钟** | DeleteCluster API 本身只需 2-5 秒就返回成功，timeout 完全用不上 |

**关键**：Pulumi 只等待 API 调用返回，不等待后台 ENI 清理。

## ✅ 解决方案

### 方案 1：使用智能脚本（推荐）

```bash
cd pulumi_ragflow
./smart-destroy.sh ali
```

**功能**：
- ✅ 自动检测 destroy 失败
- ✅ 等待 ENI 清理
- ✅ 自动清理孤立 ENI
- ✅ 自动重试

### 方案 2：手动流程

```bash
# 步骤 1: 第一次 destroy (允许失败)
pulumi destroy -s ali -y

# 步骤 2: 等待 10 分钟
sleep 600

# 步骤 3: 手动清理 ENI (可选)
./cleanup_orphaned_eni.sh vsw-xxx1 vsw-xxx2

# 步骤 4: 再次 destroy (应该成功)
pulumi destroy -s ali -y
```

## 📁 相关文件

| 文件 | 用途 |
|------|------|
| [smart-destroy.sh](pulumi_ragflow/smart-destroy.sh) | 智能删除脚本（推荐） |
| [cleanup_orphaned_eni.sh](pulumi_ragflow/cleanup_orphaned_eni.sh) | ENI 清理工具 |
| [ENI_VSWITCH_CLEANUP_RESEARCH.md](pulumi_ragflow/ENI_VSWITCH_CLEANUP_RESEARCH.md) | 完整调研报告 |
| [ENI_CLEANUP_TIMEOUT_ANALYSIS.md](pulumi_ragflow/ENI_CLEANUP_TIMEOUT_ANALYSIS.md) | Timeout 方案分析 |

## 🔍 如何确认 ENI 是否清理完成

```bash
# 方法 1: 使用 aliyun CLI
aliyun ecs DescribeNetworkInterfaces \
  --RegionId cn-shanghai \
  --VSwitchId vsw-xxx \
  --output json | jq '.TotalCount'

# 方法 2: 在控制台查看
# https://ecs.console.aliyun.com/#/network/region/cn-shanghai
```

## 📚 技术细节

### Pulumi Destroy 流程

```
0s     DeleteCluster API → 立即返回成功 (2-5s)
1s     Pulumi 继续删除 vSwitch → 失败 (ENI 还在)
5-10m  后台 ENI 清理完成
10m    重试 destroy → 成功 ✓
```

### 为什么不推荐在代码中加延迟？

1. **Pulumi 没有直接的 API** 来控制 destroy 延迟
2. **需要自定义 Provider**（实现复杂）
3. **每次删除都要等待**（即使 ENI 已经清理完）
4. **灵活性差**（无法动态判断是否需要等待）

## 🎯 最佳实践

1. **使用 smart-destroy.sh** 脚本自动处理
2. **接受现实**：AS K/ACK 清理需要时间
3. **不要频繁重试**：等待 10 分钟让后台清理完成
4. **保持清洁**：定期检查并清理孤立资源

## 🆘 如果还是失败

1. **检查 vSwitch 上还有哪些资源**：
   ```bash
   aliyun ecs DescribeNetworkInterfaces --RegionId cn-shanghai --VSwitchId vsw-xxx
   ```

2. **手动删除 ENI**（使用控制台或 API）

3. **联系阿里云技术支持**（如果 ENI 卡在特殊状态）

## 📖 参考资料

- [阿里云 ASK 集群删除文档](https://help.aliyun.com/zh/ack/serverless-kubernetes/user-guide/delete-a-cluster-2)
- [阿里云管理弹性网卡](https://help.aliyun.com/zh/ecs/user-guide/manage-eni)
- [完整技术调研](ENI_VSWITCH_CLEANUP_RESEARCH.md)
