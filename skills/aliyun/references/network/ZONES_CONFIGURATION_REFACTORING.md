# Zones Configuration Refactoring Summary

## Overview
This refactoring eliminates all automatic zone detection logic and requires manual zone specification to ensure infrastructure stability across Pulumi deployments.

## Changes Made

### 1. Configuration Changes (`Pulumi.ali.yaml`)
- **Renamed**: `pulumi_ragflow:preferred_zones` → `pulumi_ragflow:zones`
- **Made Required**: Zones must now be explicitly configured (minimum 2 zones)
- **Added Documentation**: Comprehensive explanation of why manual specification is required
- **Set Default Value**: `cn-shanghai-b,cn-shanghai-e` (zones with confirmed stock)

### 2. Code Refactoring (`aliyun_helpers.go`)

#### Functions Removed:
- `queryZonesWithStock()` - Previously queried ECS stock via Aliyun API
- `createECSClient()` - Created ECS SDK client for stock queries

#### Functions Modified:
- `CreateVSwitchesForCluster()` - Updated to use `readZonesFromConfig()` instead of `queryZonesDeterministically()`
- **New Function**: `readZonesFromConfig()` - Simple config reader with validation

#### Imports Cleaned Up:
- Removed `sort` package (no longer needed)
- Removed `darabonbaopenapi` package (ECS SDK)
- Removed `ecs20140526` package (ECS SDK)

### 3. Key Behavioral Changes

#### Before (Dynamic Zone Selection):
1. Query all available zones in region via Aliyun API
2. Check if user configured `preferred_zones`
3. If yes: Filter and use preferred zones
4. If no: Query ECS stock for each zone
5. Sort zones alphabetically
6. Select first N zones

**Problem**: If available zones or stock levels change, different zones get selected → vSwitches recreated

#### After (Manual Zone Specification):
1. Read `pulumi_ragflow:zones` from config (REQUIRED)
2. Validate at least N zones are specified
3. Use zones in the order specified by user
4. Create vSwitches in exactly those zones

**Benefit**: Absolute stability - same zones always used unless config is changed

## Configuration Example

```yaml
# Pulumi.ali.yaml
config:
  pulumi_ragflow:zones: cn-shanghai-b,cn-shanghai-e
```

## Why Manual Specification?

### Pulumi Random Resources Problem
Even with deterministic approaches, dynamic selection carries risks:

1. **Random Selection** (previous implementation):
   - Different seed → different zones
   - Explicitly non-deterministic

2. **Deterministic Selection** (alphabetical sort):
   - Changes to candidate pool → different zones
   - Example: Zone `cn-shanghai-c` gains stock, becomes first alphabetically
   - Result: vSwitches recreated in new zone

3. **Manual Specification** (current):
   - User explicitly controls which zones
   - No API calls = no surprise changes
   - Infrastructure stability guaranteed

### Finding Zones with Stock
Users can query zone stock manually using aliyun CLI:

```bash
aliyun ecs DescribeAvailableResource \
  --RegionId cn-shanghai \
  --DestinationResource Zone \
  --IoOptimized optimized \
  --InstanceType ecs.c6.large
```

**Key Findings for cn-shanghai**:
- Total zones: 10 (a, b, c, d, e, k, l, m, n, o)
- Zones with stock: b, e
- Other zones: No stock or SoldOut

## Validation

The new implementation validates:
1. ✅ Zones configuration is set (required)
2. ✅ At least 2 zones specified (for multi-AZ high availability)
3. ✅ Zones used in exact order specified by user

## Compilation
```bash
cd pulumi_ragflow
go build -v
```
✅ Compiles successfully

## Files Modified
1. `pulumi_ragflow/Pulumi.ali.yaml` - Configuration and documentation
2. `pulumi_ragflow/aliyun_helpers.go` - Code refactoring

## Dependencies Removed
- `github.com/alibabacloud-go/ecs-20140526/v4` - ECS SDK (no longer needed)

## Migration Notes

For existing deployments:
1. Update `Pulumi.<stack>.yaml` to set `pulumi_ragflow:zones`
2. Run `pulumi up` - zones will be read from config
3. No infrastructure changes unless zones differ from previous selection

**Important**: This is a **breaking change** if:
- You were relying on auto-detection
- Your current deployment uses zones different from what you configure
- You don't set `pulumi_ragflow:zones` at all

## Testing
```bash
# Preview deployment
pulumi preview

# Deploy (if preview looks correct)
pulumi up
```

Expected behavior:
- ✅ Zones read from config
- ✅ vSwitches created in configured zones
- ✅ No automatic zone detection API calls
- ✅ Stable across multiple `pulumi up` operations

---
**Date**: 2026-02-05  
**Author**: Claude Code  
**Related Issue**: Zone stability in multi-AZ deployments
