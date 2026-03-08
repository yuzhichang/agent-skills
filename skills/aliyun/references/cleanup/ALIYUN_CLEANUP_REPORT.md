# Aliyun 资源清理报告

## 清理时间
2026-02-05

## 清理目标
清理 Aliyun (阿里云) 资源，同时保留：
- ✅ ACR (Container Registry) - 容器镜像仓库
- ✅ OSS (Object Storage Service) - 对象存储
- ✅ RAM (Resource Access Management) - 访问控制

---

## 清理结果

### 已删除的资源 ✅

| 资源类型 | 状态 |
|---------|------|
| Kubernetes 集群 (ACK) | ✅ 已删除 |
| VPC 虚拟私有云 | ✅ 已删除 |
| VSwitch 交换机 | ✅ 已删除 |
| Security Groups 安全组 | ✅ 已删除 |
| RDS 数据库实例 | ✅ 已删除 |
| ALB 应用负载均衡 | ✅ 已删除 |
| SLB 负载均衡 | ✅ 已删除 |
| NAT Gateway 网关 | ✅ 已删除 |
| ECI 容器组 | ✅ 已删除 |
| SLS 日志项目 | ✅ 已删除 |

### 保留的资源 ✅

| 资源类型 | 详情 |
|---------|------|
| **ACR** | 1 个实例运行中<br>• `cri-cy7xfknr3ysv2x64` - infiniflow - RUNNING |
| **OSS** | 3 个 Bucket<br>• `oss://cri-cy7xfknr3ysv2x64-registry`<br>• `oss://ragflow-1`<br>• `oss://ragflow-yuzhichang-prod` |
| **RAM** | • 2 个用户 (admin, agentrun-sdk-user)<br>• 57 个角色 (主要为 AliyunCC 管理角色) |

---

## 验证命令

```bash
cd pulumi_ragflow

# 查询所有资源
bash query_aliyun_resources.sh

# 验证特定资源类型
aliyun cr ListInstance                    # ACR
aliyun oss ls                             # OSS
aliyun ram ListUsers                      # RAM Users
aliyun ram ListRoles                      # RAM Roles
```

---

## 清理脚本

创建了新的清理脚本 [cleanup_aliyun_v2.sh](cleanup_aliyun_v2.sh)，支持：
- ✅ Dry-run 模式预览 (`--dry-run` flag)
- ✅ 安全删除，保留 ACR/OSS/RAM
- ✅ 彩色输出，清晰的进度显示
- ✅ 自动依赖关系处理

使用方法：
```bash
# Dry-run 预览
bash cleanup_aliyun_v2.sh --dry-run

# 实际执行
bash cleanup_aliyun_v2.sh
```

---

## ⚠️ 未完成的清理

### 孤儿 ENI 问题

有 **4 个孤儿 ENI** 阻止了 VPC 和 VSwitch 的删除：

| ENI ID | 状态 |
|--------|------|
| eni-uf67xrc46z8xv7oikwcq | InUse |
| eni-uf6b8b9q7t8ro3k6p750 | InUse |
| eni-uf64a34eof7uw0361x7f | InUse |
| eni-uf65y6fdxs2bjouacnmg | InUse |

**原因**: ECI 容器已删除但关联的 ENI 未自动清理 (Aliyun ECI 已知问题)

**阻塞的资源**:
- ❌ VPC: vpc-uf623yib7wgblxw8bgu4v
- ❌ VSwitch: vsw-uf6iory0849tnae3fsyeh, vsw-uf68jcej0tsmqtod2gvkp
- ❌ SecurityGroup: sg-uf64gawf5mu02hwkgjvj

**解决方案**: 详细说明见 [ORPHAN_ENI_CLEANUP.md](ORPHAN_ENI_CLEANUP.md)

1. 通过控制台强制删除 (推荐): https://ecs.console.aliyun.com → 网络和安全 → 弹性网卡
2. 提交工单请求后台协助
3. 等待 24-48 小时自动清理

---

## 后续步骤

1. ✅ 验证 ACR、OSS、 RAM 资源完整
2. ⚠️ **通过控制台删除孤儿 ENI** (阻止 VPC 清理)
3. ENI 删除后，执行以下命令清理剩余资源:
   ```bash
   # 删除安全组
   aliyun ecs DeleteSecurityGroup --RegionId cn-shanghai --SecurityGroupId sg-uf64gawf5mu02hwkgjvj

   # 删除 VSwitch
   aliyun vpc DeleteVSwitch --RegionId cn-shanghai --VSwitchId vsw-uf6iory0849tnae3fsyeh
   aliyun vpc DeleteVSwitch --RegionId cn-shanghai --VSwitchId vsw-uf68jcej0tsmqtod2gvkp

   # 删除 VPC
   aliyun vpc DeleteVpc --RegionId cn-shanghai --VpcId vpc-uf623yib7wgblxw8bgu4v --force
   ```
4. 清理 Pulumi stacks (如果需要):
   ```bash
   pulumi stack ls
   pulumi stack rm <stack-name>
   ```

---

## ✅ 最终解决方案

**正确的删除顺序**:
```
1. VSwitch (通过控制台删除，自动处理孤儿 ENI)
   ↓
2. SecurityGroup (CLI 删除)
   ↓
3. VPC (Pulumi destroy 自动删除)
```

**关键发现**:
- ⭐ **控制台比 CLI 更强大**: 能级联删除孤儿 ENI
- ⭐ **删除顺序很重要**: VSwitch → SecurityGroup → VPC
- ⭐ **混合模式最可靠**: 控制台处理问题资源 + Pulumi 处理常规资源

详见 [ALIYUN_CLEANUP_LESSONS.md](ALIYUN_CLEANUP_LESSONS.md)

## 总结

✅ **所有资源清理成功！** 通过控制台删除 VSwitch 后，成功清理了所有资源

✅ **保留的资源**: ACR、OSS、RAM 完整保留
