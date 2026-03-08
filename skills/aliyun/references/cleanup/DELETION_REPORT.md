# 阿里云资源清理报告

## 执行时间
2026-02-02

## 删除摘要

### ✅ 成功删除的资源

#### 安全组 (5/6)
- ✅ sg-uf600z2fwarn8j81kzr8
- ✅ sg-uf66iov180oqt931yl8v
- ✅ sg-uf68e2um1a52lsdbsial
- ✅ sg-uf6emb0g3ud14oyz2nde
- ✅ sg-uf6iunp34w27oz8q7r1l
- ❌ sg-uf65p2u1okbnqp8gbdiq (仍有实例关联)

#### VSwitch (9/10+)
- ✅ vsw-uf60auq1nnkc32n2lk096
- ✅ vsw-uf61ig5srtcnrc32k61oy
- ✅ vsw-uf68s03qeiz55avl7mnyv
- ✅ vsw-uf690j0ng8auprg0a1y0g
- ✅ vsw-uf6a1om2sv6c5aotz3prp
- ✅ vsw-uf6i1vp5cki31x5yshsb2
- ✅ vsw-uf6kragtj6vtxzu8art2o
- ✅ vsw-uf6pltoougrbeyxq75bj8
- ✅ vsw-uf6qye2ljjzotxe2r2q74
- ✅ vsw-uf6sscvkjlsp18x6urxhd
- ✅ vsw-uf6vib6m84ipoj0cky8m5
- ❌ vsw-uf61wd35qihqro6vqxctg (ENI依赖)

#### VPC (8/11+)
- ✅ vpc-c20b9d1facf5447dbbe2d5f41e38c0e99
- ✅ vpc-c3f8ad11236324fde9dbb6baed5144a8e
- ✅ vpc-c7ca1cf755bee426288143e6c0eb50474
- ✅ vpc-cac0fa79e69674094b234e853b75bb994
- ✅ vpc-uf62b3iw6wffm8zmvwryz
- ✅ vpc-uf62dohk4xbnq80io01of
- ✅ vpc-uf69y3jfdgb7h8r1u948g
- ✅ vpc-uf6jdvpxn9dfnygqiumr2
- ✅ vpc-uf6pdxbsl9j54bmj5fj8l
- ✅ vpc-uf6ydr6hjethddldtd3c6
- ❌ vpc-uf6eu39v1noyez5iav00d (VSwitch依赖)

### ⚠️ 剩余资源（需要手动处理）

#### 1. ECI容器实例（阻塞根因）
```
ID: eci-uf69pgoldjbv7lxb3dbw
状态: 运行中
关联资源:
  - ENI: eni-uf63zvusthnuvmkj0tg8
  - VSwitch: vsw-uf61wd35qihqro6vqxctg
  - VPC: vpc-uf6eu39v1noyez5iav00d
```

#### 2. 网络接口 (ENI)
```
ID: eni-uf63zvusthnuvmkj0tg8
类型: Primary
状态: InUse
关联实例: eci-uf69pgoldjbv7lxb3dbw
```

#### 3. VSwitch
```
ID: vsw-uf61wd35qihqro6vqxctg
状态: Available
阻塞原因: ENI依赖
```

#### 4. VPC
```
ID: vpc-uf6eu39v1noyez5iav00d
状态: Available
阻塞原因: VSwitch依赖
```

#### 5. 安全组
```
ID: sg-uf65p2u1okbnqp8gbdiq
阻塞原因: 实例依赖
```

## 🔐 权限问题

当前使用的阿里云账号是**子账号**（SubUser），缺少以下权限：
- **ECI删除权限**: `Forbidden.Unauthorized`

## 📋 清理建议

### 方案1: 使用主账号删除（推荐）
1. 登录阿里云控制台
2. 切换到主账号或具有完整权限的账号
3. 执行以下操作：
   - 删除ECI容器实例: `eci-uf69pgoldjbv7lxb3dbw`
   - 删除安全组: `sg-uf65p2u1okbnqp8gbdiq`
   - VSwitch和VPC将在上述资源删除后自动清理

### 方案2: 授予子账号权限
在RAM控制台授予当前子账号以下权限：
- `eci:DeleteContainerGroup`
- `ecs:DeleteSecurityGroup` (如果尚未授权)

### 方案3: 使用控制台手动删除
1. 访问 [ECI控制台](https://eci.console.aliyun.com/)
2. 找到容器实例 `eci-uf69pgoldjbv7lxb3dbw`
3. 手动删除
4. 删除完成后，重新运行清理脚本

## 🔍 验证清理

完成上述步骤后，运行以下命令验证：

```bash
# 检查VPC
aliyun vpc DescribeVpcs --RegionId cn-shanghai

# 检查VSwitch
aliyun vpc DescribeVSwitches --RegionId cn-shanghai

# 检查安全组
aliyun ecs DescribeSecurityGroups --RegionId cn-shanghai

# 检查ENI
aliyun ecs DescribeNetworkInterfaces --RegionId cn-shanghai
```

## 📝 备注

- 大部分资源已成功清理
- 剩余资源因ECI容器的存在而形成依赖链
- 建议先解决ECI容器问题，然后重新运行清理脚本
