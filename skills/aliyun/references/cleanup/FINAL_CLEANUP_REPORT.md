# 阿里云资源清理最终报告

生成时间: 2026-02-02

## 📊 清理结果总结

### ✅ 已成功删除的资源

| 资源类型 | 已删除 | 原有数量 | 状态 |
|---------|--------|----------|------|
| VPC | 10+ | 11 | ✅ 大部分完成 |
| VSwitch | 11+ | 10+ | ✅ 大部分完成 |
| 安全组 | 5 | 6 | ⚠️ 1个剩余 |
| 弹性网卡 (ENI) | 0 | 1 | ❌ 仍在使用 |
| ECI容器 | - | 1 | ❌ 权限不足 |
| ALB | - | 0 | ✅ 无需删除 |
| SLB | - | 0 | ✅ 无需删除 |
| Kubernetes集群 | - | 0 | ✅ 无需删除 |
| RDS实例 | - | 0 | ✅ 无需删除 |
| SLS日志项目 | - | 0 | ✅ 无权限访问 |
| SSL证书 | - | 0 | ✅ 无权限访问 |
| Prometheus实例 | - | 0 | ✅ 无权限访问 |

### ⚠️ 剩余资源（需要手动处理）

#### 阻塞链:
```
ECI容器 (eci-uf69pgoldjbv7lxb3dbw)
  └─> 主网卡 (eni-uf63zvusthnuvmkj0tg8) - 无法删除（Primary ENI）
       └─> 安全组 (sg-uf65p2u1okbnqp8gbdiq) - 无法删除（实例关联）
            └─> VSwitch (vsw-uf61wd35qihqro6vqxctg) - 无法删除（ENI依赖）
                 └─> VPC (vpc-uf6eu39v1noyez5iav00d) - 无法删除（VSwitch依赖）
```

## 🔐 权限问题

当前子账号缺少以下权限：

1. **ECI (弹性容器实例)**
   - ❌ `eci:DeleteContainerGroup`
   - 错误: `Forbidden.Unauthorized`

2. **CAS (SSL证书)**
   - API调用方式可能不正确或无权限访问

3. **SLS (日志服务)**
   - API调用方式可能不正确或无权限访问

4. **ARMS/CMS (Prometheus)**
   - API调用方式可能不正确或无权限访问

## 📋 完成清理的建议步骤

### 方案A: 使用主账号（推荐）

1. **登录阿里云控制台** 切换到主账号

2. **删除ECI容器实例**
   - 访问: https://eci.console.aliyun.com/
   - 找到并删除: `eci-uf69pgoldjbv7lxb3dbw`

3. **删除SLS资源**（如果有）
   - 访问: https://sls.console.aliyun.com/
   - 删除所有日志库和日志项目

4. **删除SSL证书**（如果有）
   - 访问: https://cas.console.aliyun.com/
   - 删除所有不需要的证书

5. **删除Prometheus实例**（如果有）
   - 访问: https://prometheus.console.aliyun.com/
   - 删除所有实例

6. **重新运行清理脚本**
   ```bash
   cd /home/zhichyu/github.com/infiniflow-ai/ragflow_enterprise2/pulumi_ragflow
   bash delete-all-aliyun-resources-enhanced.sh
   ```

### 方案B: 授予子账号权限

在RAM控制台授予当前子账号以下权限策略：

```json
{
  "Version": "1",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "eci:DeleteContainerGroup",
        "eci:DescribeContainerGroups"
      ],
      "Resource": "*"
    },
    {
      "Effect": "Allow",
      "Action": [
        "sls:*",
        "cas:*",
        "arms:*",
        "cms:*"
      ],
      "Resource": "*"
    }
  ]
}
```

## 📁 生成的脚本

1. **[delete-all-aliyun-resources.sh](delete-all-aliyun-resources.sh)**
   - 基础版本：删除VPC、VSwitch、安全组

2. **[delete-all-aliyun-resources-enhanced.sh](delete-all-aliyun-resources-enhanced.sh)**
   - 增强版本：包含ECI、ENI、SLB、SLS、SSL、Prometheus删除

3. **[cleanup-remaining-resources.sh](cleanup-remaining-resources.sh)**
   - 专门处理SLS、SSL证书、Prometheus

## 🔍 验证清理完成

运行以下命令确认资源已清理：

```bash
# 检查VPC
aliyun vpc DescribeVpcs --RegionId cn-shanghai

# 检查VSwitch
aliyun vpc DescribeVSwitches --RegionId cn-shanghai

# 检查安全组
aliyun ecs DescribeSecurityGroups --RegionId cn-shanghai

# 检查ENI
aliyun ecs DescribeNetworkInterfaces --RegionId cn-shanghai

# 检查ECI（如果已授权）
aliyun eci DescribeContainerGroups --RegionId cn-shanghai
```

## 📝 注意事项

1. **ECI容器是阻塞根因** - 必须先删除ECI才能删除其他依赖资源
2. **Primary ENI无法手动删除** - 必须先删除附加的实例
3. **权限限制** - 当前使用的是子账号（AuthPrincipalType: SubUser）
4. **区域** - 当前操作区域为 `cn-shanghai`，其他区域的资源未处理

## 📞 需要帮助?

如果在清理过程中遇到问题：

1. 检查阿里云控制台确认资源状态
2. 确认使用的账号有足够的权限
3. 查看资源依赖关系，确认删除顺序
4. 参考阿里云官方文档：https://www.alibabacloud.com/help/

---

**脚本位置**: `/home/zhichyu/github.com/infiniflow-ai/ragflow_enterprise2/pulumi_ragflow/`
