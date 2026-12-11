# 智慧停车管理系统

面向校园 / 园区停车场的 Web 管理系统。入口摄像头抓拍车头照片，系统自动识别车牌，判定进场或出场；
出场按计费规则自动计算停车费，生成可追溯的停车记录；管理员维护车辆档案、月卡、车位与计费规则，
通过看板掌握车位占用与收入情况。

## 一、技术栈

| 部分 | 说明 |
| --- | --- |
| 后端 | Python 3.12 + Django 4.2（需求写的是 3.10 / 4.2，本机用 3.12 实测通过） |
| 数据库 | MySQL 8.0（PyMySQL 驱动，免编译 mysqlclient） |
| 前端 | Bootstrap 5.3 + 原生 JavaScript（Ajax）+ ECharts 5.5，全部本地化，断网可用 |
| 车牌识别 | hyperlpr3 0.1.3（ONNX 预训练模型，CPU 推理，不做模型训练） |
| Excel | openpyxl（月卡导入、记录导出） |
| 图片验证码 | Pillow |

## 二、功能清单

1. **登录认证**：用户名 + 密码 + 4 位图片验证码（点击刷新），密码加密存储，Session 登录，支持注销；
   未登录访问业务页面统一跳转登录页（`parking/middleware.py` 白名单）。
2. **页面框架**：母版 `templates/base.html` + 子模板继承，顶部导航含系统名、模块入口与下拉菜单。
3. **车辆档案**：列表（车牌、车主、手机号、车型、是否月卡、照片）、关键字搜索、分页保留条件；
   新增/编辑共用弹窗，Ajax 提交，ModelForm 校验中国车牌与手机号；删除二次确认后异步执行并局部刷新。
4. **月卡管理**：关联车辆、生效/到期日期（日期控件）、金额、状态；到期早于生效给字段级错误；
   Excel 批量导入（已有有效月卡跳过并统计）；有效期内出场自动免费。
5. **车辆入场**：浏览器摄像头抓拍 → Ajax 上传 → 返回车牌、置信度、车牌框、耗时、抓拍图 URL；
   无未结束记录则建单；同车牌 60 秒内幂等；已有在场记录再进场记“重复入场”异常；车位满拒绝并记异常。
6. **车辆出场计费**：自动配对入场记录，计算时长与金额；免费 15 分钟、首小时 5 元、之后 2 元/小时、
   15 分钟向上取整、单日封顶 30 元、跨天按自然日分别计算；保存双抓拍图、置信度与计费明细；
   无入场记录记异常并支持人工补录入场时间后结算；低置信/识别失败可人工确认车牌（标记人工录入）。
7. **停车记录台账**：按车牌、状态、日期区间筛选，分页保留条件；中文状态；自动关联操作员与车辆；
   按当前筛选导出 Excel。
8. **数据看板**：今日入场、出场、在场车辆/总车位、占用率、今日收入、待处理异常；近 7 日收入折线、
   车型分布饼图、24 小时进场柱状图（ECharts 本地文件），点击折线可跳转当日流水。
9. **异常台账**：无入场记录、重复入场、超时未出场、识别低置信、车位已满；可标记处理并记录处理人/时间。
10. **扩展功能**：操作日志、月卡到期提醒、车牌格式前端实时校验、图表联动、人工补录留痕。

## 三、目录结构

```
smart_parking/
├── manage.py
├── requirements.txt
├── config/                     # 项目配置
│   ├── __init__.py             # PyMySQL 驱动注册
│   ├── settings.py             # 数据库、静态文件、业务参数（识别阈值等）
│   └── urls.py
├── parking/                    # 业务应用
│   ├── models.py               # 8 张表（需求要求至少 7 张）
│   ├── forms.py                # 车辆 / 月卡 ModelForm（含车牌校验）
│   ├── views.py                # 页面 + 全部 Ajax 接口
│   ├── services.py             # 进场、出场、补录、超时扫描等业务逻辑
│   ├── helpers.py              # 统一响应、分页、Excel 下载
│   ├── middleware.py           # 登录校验白名单
│   ├── urls.py
│   ├── tests.py                # 计费规则单元测试
│   ├── utils/
│   │   ├── plate.py            # 车牌识别（hyperlpr3 封装，可离线）
│   │   └── billing.py          # 计费纯函数（不依赖 Django）
│   └── management/commands/seed_demo.py   # 演示数据
├── templates/
│   ├── base.html               # 母版（顶部导航 + 下拉菜单）
│   └── parking/                # 登录、看板、车辆、月卡、进出场、记录、异常、设置、日志
├── static/
│   ├── vendor/                 # Bootstrap 5、ECharts（本地）
│   ├── css/parking.css
│   ├── js/app.js               # Ajax 封装、提示、字段错误、确认弹窗、分页
│   ├── js/camera.js            # 摄像头开启 / 抓拍
│   └── demo/                   # 演示用车牌图片（无摄像头时体验识别）
└── media/                      # 上传的车辆照片、抓拍图
```

## 四、运行步骤

### 1. 环境

```powershell
cd C:\Users\Administrator\Documents\Trae-CN\temp_20261016_01\smart_parking
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

### 2. 数据库

MySQL 8 中创建数据库（默认账号 root / 123456，可在 `config/settings.py` 修改）：

```sql
CREATE DATABASE smart_parking CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

```powershell
python manage.py migrate
python manage.py seed_demo     # 生成演示账号、车辆、月卡、记录、异常
```

### 3. 启动

```powershell
python manage.py runserver 127.0.0.1:8003
```

浏览器访问 **http://127.0.0.1:8003/**（必须用 127.0.0.1 或 localhost，浏览器才允许调用摄像头）。

### 4. 演示账号

| 账号 | 密码 | 角色 | 权限 |
| --- | --- | --- | --- |
| admin | admin123 | 管理员 | 全部功能（车辆、月卡、车位、计费规则、报表、异常） |
| cashier | cashier123 | 收费员 | 进出场识别、人工确认、记录查询、异常处理 |

## 五、演示流程建议

1. 用 admin 登录 → 数据看板查看指标与图表（点击折线某天可跳转当日流水）。
2. 车辆档案 → 新增车辆（可上传照片）→ 输入非法车牌观察字段级错误 → 删除时二次确认。
3. 月卡管理 → 新增月卡（到期日期早于生效日期会报错）→ 下载模板 → 批量导入。
4. 车辆入场 → 开启摄像头抓拍；没有摄像头时点击“京C66888”演示图片，走真实识别与建单流程；
   再次点击同一图片可看到 60 秒幂等提示。
5. 车辆出场 → 点击“京E34567”演示图片，查看时长、金额与计费明细；再点一次该车演示图会提示无入场记录，
   可用“人工补录入场时间结算”。
6. 停车记录 → 按状态/日期筛选 → 导出 Excel；异常台账 → 标记处理（记录处理人与时间）。

## 六、接口约定

- 所有 Ajax 接口统一返回：
  ```json
  {"status": true, "data": {}, "error": null}
  ```
- 表单校验失败：HTTP 200 + `status=false`，并返回字段级错误：
  ```json
  {"status": false, "error": "请检查表单填写", "errors": {"plate_number": ["车牌号格式不正确"]}}
  ```
- 主要接口：

| 方法 | 地址 | 说明 |
| --- | --- | --- |
| GET | `/api/vehicles/` | 车辆分页列表（q/page/page_size） |
| POST | `/api/vehicles/save/` | 新增/编辑车辆（id 为空即新增） |
| POST | `/api/vehicles/<id>/delete/` | 删除车辆 |
| GET | `/api/monthly-cards/` | 月卡分页列表 |
| POST | `/api/monthly-cards/save/` | 新增/编辑月卡 |
| POST | `/api/monthly-cards/import/` | Excel 批量导入 |
| GET | `/api/monthly-cards/template/` | 下载导入模板 |
| POST | `/api/parking/entry/` | 入场识别（image / plate） |
| POST | `/api/parking/exit/` | 出场识别与计费 |
| POST | `/api/parking/exit/settle/` | 人工补录入场时间后结算 |
| GET | `/api/records/` | 记录分页筛选 |
| GET | `/records/export/` | 按筛选导出 Excel |
| GET | `/api/dashboard/` | 看板聚合数据 |
| GET | `/api/anomalies/` | 异常列表 |
| POST | `/api/anomalies/<id>/handle/` | 标记异常已处理 |
| POST | `/api/billing-rule/update/` | 修改计费规则（管理员） |
| POST | `/api/lot/update/` | 修改车场与总车位（管理员） |
| GET | `/api/logs/` | 操作日志（管理员） |
| GET | `/api/engine/status/` | 识别引擎状态 |

## 七、关键实现说明

- **识别**：`parking/utils/plate.py` 单例加载 hyperlpr3，返回车牌、置信度、车牌框、耗时；阈值配置在
  `settings.PLATE_RECOGNIZE_THRESHOLD`（默认 0.80），低于阈值返回 `low_confidence`，前端提示人工确认。
  模型权重在首次运行时下载到 `C:\Users\<用户名>\.hyperlpr3\20230229\onnx`，之后断网可识别。
- **计费**：`parking/utils/billing.py` 为纯函数 `calculate_fee(entry, exit, rule)`，规则参数来自数据库
  `BillingRule`，视图不写死任何金额；跨天按自然日切分，每天单独封顶后相加。
- **幂等**：`settings.ENTRY_IDEMPOTENT_SECONDS`（默认 60 秒）内同车牌重复入场请求直接返回原记录。
- **异常**：`services.create_anomaly` 对“同一记录 + 同一类型”的待处理异常去重；超时未出场由
  `services.scan_overdue()` 在打开看板/异常页时自动扫描。
- **安全**：密码经 Django 哈希；所有写操作校验登录与角色；POST 走 CSRF Token；车牌、手机号双重校验。

## 八、常见问题

1. **摄像头无法开启**：必须 `http://127.0.0.1:8003` 访问；检查浏览器是否允许摄像头权限；可用“上传照片”或演示图片代替。
2. **识别引擎不可用**：确认已安装 `hyperlpr3` / `onnxruntime` / `opencv-python`；首次导入需要联网下载模型权重。
3. **数据库连接失败**：修改 `config/settings.py` 中 MySQL 账号密码，确认 MySQL 服务已启动。
4. **端口被占用**：`runserver 127.0.0.1:8003` 换个端口即可（如 8004）。
5. **测试**：`python manage.py test parking`（计费规则 12 个用例）。
