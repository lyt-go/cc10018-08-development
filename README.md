# 海洋环境监测数据分析系统

海洋学家、监测工程师和数据分析师共同管理海洋监测站点，记录水质与生物多样性数据，分析生态环境变化趋势后按监测周期编制评估报告。

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/views/SedimentReviewView.vue  剖面批量送审与复核
│   ├── src/views/ReportEvidenceView.vue  报告证据闸与回查
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/review.py    剖面复核单与报告证据接口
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
| 站点登记 | `station_register` | 监测站点 | 站点编号、站点名称、所属海域 |
| 水质监测 | `water_quality` | 水质数据 | 监测站点、水温读数、盐度读数 |
| 浮游生物调查 | `plankton_survey` | 浮游生物记录 | 调查站点、网具型号、采样深度 |
| 底栖生物调查 | `benthos_survey` | 底栖生物记录 | 调查站点、底质类型、采样工具 |
| 沉积物分析 | `sediment_analysis` | 沉积物样品 | 采样站点、采样深度、粒度组成 |
| 营养盐监测 | `nutrient_monitor` | 营养盐数据 | 监测站点、硝酸盐浓度、磷酸盐浓度 |
| 赤潮预警 | `red_tide_alert` | 赤潮记录 | 发生海域、优势藻种、藻密度 |
| 海气观测 | `meteorological_obs` | 气象数据 | 观测站点、风速读数、风向数据 |
| 海流测量 | `current_measure` | 海流数据 | 测量站点、流速数据、流向数据 |
| 生物多样性评估 | `biodiversity_index` | 评估记录 | 评估区域、Shannon指数、Simpson指数 |
| 污染源排查 | `pollution_source` | 排查记录 | 排查区域、污染类型、疑似来源 |
| 栖息地制图 | `habitat_map` | 栖息地图层 | 图层名称、覆盖海域、底质类型 |
| 设备部署 | `equipment_deploy` | 设备记录 | 设备编号、设备类型、部署站点 |
| 数据校准 | `data_calibration` | 校准记录 | 仪器编号、校准项目、标准值 |
| 调查航次 | `research_voyage` | 航次档案 | 航次编号、调查海域、起止日期 |
| 模型模拟 | `model_simulation` | 模拟记录 | 模拟主题、模型类型、输入参数 |
| 评价报告 | `assessment_report` | 报告档案 | 报告标题、监测周期、评价海域 |
| 协作单位 | `cooperation_unit` | 协作档案 | 单位名称、协作内容、协作周期 |

## 沉积物剖面复核与报告证据

沉积物分析不再逐条送审，而是按监测站点把同一剖面的多个深度**批量送审**生成一张剖面复核单，
相关状态流转集中在 `services/sediment_analysis.py`，报告证据闸在 `services/assessment_report.py`。

领域规则：

- 一张复核单只属于一个站点；跨站点提交时主站点正常建单，其余样品**逐行拦截**并在 `rejected_rows` 标明被拦的是哪一行及原因。
- 同一站点同时只允许一张未受理的当前复核单；并发/重复送审加锁并入同一张单，不重复生成。
- 复核单内按取样深度记录明细，同一深度的平行样**每条原值单独保留**；复核结论分「已通过 / 已退回」，退回行带阻塞原因与需要补测的项目。
- 退回后登记新的补测样品并「补交挂单」，继续走**原复核单**；新明细通过后，旧退回行转为 `superseded` 留痕，原值仍可回查，整单才能受理。
- 评价报告只能引用「已通过」复核的深度：起草时即可预览可用依据与阻塞依据；草稿可只覆盖部分深度并标注「可继续 / 待整单确认」；正式提交时未通过复核的深度整单拦截，未复核读数不会进入证据列表。
- 报告提交成功即固化证据快照，之后复核单继续流转不影响已提交/已发布报告；可通过引用关系回查每条证据。

主要接口（固定路径，先于通用 `/api/{module}` 路由注册）：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/review-sheets/submit` | 选中样品批量送审，返回复核单与逐行拦截信息 |
| POST | `/api/review-sheets/{id}/decisions` | 录入各深度「通过/退回」结论 |
| POST | `/api/review-sheets/{id}/resubmit` | 补测样品挂回原复核单 |
| POST | `/api/review-sheets/{id}/accept` | 全部深度通过后整单受理 |
| GET | `/api/sediment-profile/{station}` | 按站点查看可用/阻塞深度证据 |
| POST | `/api/assessment-report/draft` | 发起指定深度的草稿受理 |
| POST | `/api/assessment-report/{id}/submit` | 证据闸校验后提交报告 |
| GET | `/api/assessment-report/{id}/evidence` | 回查报告固化的证据快照 |

前端入口：侧边栏「剖面复核」（`/sediment-review`）与「报告证据管理」（`/report-evidence`）。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 每个模块仍保留独立`backend/app/services/<模块>.py`，用于承载各模块业务逻辑。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
- 剖面复核单是沉积物模块的领域对象，存于 `store.review_sheets`，不计入 18 个业务模块表。
