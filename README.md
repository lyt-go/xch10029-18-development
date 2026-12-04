# 地质灾害隐患点管理系统

地质工程师、监测员和应急指挥员共同管理地质灾害隐患点巡查监测，记录变形数据和触发因素，核验预警等级后启动应急响应方案。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              20个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 隐患点登记 | `hazard_point` | 隐患点 | 隐患点编号、灾害类型、地理位置 |
| 监测设备 | `monitor_device` | 仪器档案 | 设备编号、设备类型、安装位置 |
| 位移监测 | `displacement_data` | 位移数据 | 关联设备、水平位移、垂直位移 |
| 降雨记录 | `rainfall_record` | 降雨数据 | 监测站点、小时雨量、日累计雨量 |
| 巡查路线 | `patrol_route` | 巡查方案 | 路线名称、途经隐患点、巡查周期 |
| 现场检查 | `site_inspect` | 检查记录 | 检查隐患点、检查项目、检查结果 |
| 应急方案 | `emergency_plan` | 应急预案 | 方案名称、适用灾种、响应级别 |
| 疏散演练 | `evacuation_drill` | 演练记录 | 演练方案、演练区域、参与人数 |
| 预警发布 | `early_warning` | 预警信息 | 预警编号、隐患点、预警等级 |
| 避让搬迁 | `relocate_record` | 搬迁档案 | 隐患点、受威胁户数、受威胁人数 |
| 地质调查 | `geology_survey` | 调查报告 | 调查区域、地层岩性、构造特征 |
| 专家评审 | `expert_review` | 评审意见 | 评审项目、评审专家、评审意见 |
| 工程治理 | `engineering_treat` | 治理工程 | 关联隐患点、工程类型、承建单位 |
| 资金拨付 | `fund_allocate` | 资金台账 | 项目名称、资金来源、到账金额、到账流水号、实际入账日期 |
| 工程对账核销 | `fund_writeoff` | 工程对账核销单 | 账期文件号、到账流水号、归属账期、签领班组、抵扣结算 |
| 银行补报更正 | `fund_correction` | 银行补报记录 | 到账流水号、原账期、更正后账期、实际入账日期、补登记日期 |
| 无人机巡查 | `drone_survey` | 航拍任务 | 任务区域、飞行路线、拍摄分辨率 |
| 卫星InSAR | `satellite_insar` | 形变分析 | 分析区域、数据源、形变速率 |
| 科普宣传 | `public_education` | 宣传活动 | 活动主题、宣传形式、受众群体 |
| 值班安排 | `duty_schedule` | 值班记录 | 值班人员、值班时段、值班区域 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 工程对账核销

资金拨付的到账对账行（`已拨付` 且带 `到账流水号`）可办理"导出账期明细"，
按账期文件生成工程对账核销单，交工程班组签领后核销抵扣施工结算：

- `POST /api/fund_allocate/export-period`：导出账期明细办理，入参
  `{ file_no, period, team?, settlement? }`。到账按实际入账日期归期，
  同一（账期文件号, 到账流水号）只出一张单，重导幂等；已被银行补报
  更正归期的到账自动排除。
- `fund_writeoff` 核销单：`待签领 → 已签领 → 已核销 / 已冻结`。
  同一银行到账只可核销一次，重复确认幂等返回，不再形成第二次结算；
  核销成立时关联资金台账同步登记 `已使用`。
- `fund_correction` 银行补报：更正后账期只由补报的实际入账日期推导，
  补登记日不能把上一期钱款挪进当前文件；`确认生效` 后归属不符且未核销
  的核销单一律冻结，涉及更正的上期款在本期不得被核销。原到账行与已核
  销旧单保持原值，补录内容另有自己的记录。
- `GET /api/cross/writeoff-audit?flow=<到账流水号>`：按银行流水追溯到账
  原记录、各账期文件核销单与补报记录，查清实际抵扣账期、抵扣结算归属
  与双方原文件；`GET /api/cross/treat-fund` 同步展示各工程资金对应的
  核销单与已核销金额。

场景验证（FN-348 导出、18 万双重核销拦截、RC-724 补报归上期）：

```bash
cd backend && .venv/bin/python -m tests.verify_fund_writeoff
```
