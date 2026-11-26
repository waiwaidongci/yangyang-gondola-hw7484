# 数据库初始化

`bootstrap.py` 按 SQLAlchemy 模型初始化 v1 表结构。后端启动时执行，worker 在后端健康后启动。演示台账与账号使用自然键补齐，后续更新数据时通过导入建立独立快照。

# v2 更正与重算

`bootstrap.py` 同时补齐 v2 需要的列与表：台账 `revision`、运行 `result_revision`/`target_revision`/`stats`、复核 `result_revision`，以及 `dataset_corrections` 与 `run_checkpoints`。新增列使用幂等 `ALTER TABLE`，旧库中已发布的结果与签核回填为版本 1。每个起点写入一条检查点，重算中断后从最后一个检查点继续。
