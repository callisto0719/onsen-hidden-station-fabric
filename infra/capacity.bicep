// Microsoft Fabric F2 容量の宣言。
// 使い方:
//   az deployment group create \
//     --resource-group rg-fabric-onsen \
//     --template-file capacity.bicep \
//     --parameters adminUpn=<Entra IDユーザーのUPN>
// 既存容量を流用する場合は不要。使わない間は fabric_ops.py suspend で
// 一時停止して課金を止めること。

@description('容量名（小文字英数字 3-63 文字）')
param capacityName string = 'fabriconsen01'

@description('リージョン。テナントの所在地に合わせる（例: japanwest）')
param location string = 'japanwest'

@description('容量管理者の UPN（Entra ID ユーザー）')
param adminUpn string

@description('SKU。個人利用の最小は F2')
@allowed(['F2', 'F4', 'F8', 'F16', 'F32', 'F64'])
param skuName string = 'F2'

resource capacity 'Microsoft.Fabric/capacities@2023-11-01' = {
  name: capacityName
  location: location
  sku: {
    name: skuName
    tier: 'Fabric'
  }
  properties: {
    administration: {
      members: [
        adminUpn
      ]
    }
  }
}

output capacityId string = capacity.id
output capacityName string = capacity.name
