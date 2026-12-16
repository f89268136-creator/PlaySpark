# PlaySpark P0 Agent 工作流

```mermaid
flowchart TD
    Task["Worker 领取任务并读取素材"] --> Review{"输入审核 · 创意和全部关联图片"}
    Review -->|命中红线| Rejected["rejected"]
    Review -->|通过| Plan["策划 · 规则、玩法提示、测试按键、创作选项"]
    Review -->|审核不可用| Failed["failed"]
    Plan --> Art["美工 · 色板与参考图"]
    Plan -->|按选项启用| Optional["配乐 WAV、事件音效 WAV、动画指导"]
    Art --> Dev["开发 · 生成 JavaScript 并组装候选包"]
    Optional --> Dev
    Dev -->|候选包生成后| Check{"试玩检验 · 运行错误、画面、音频事件及明确要求"}
    Dev -->|生成或组装异常| Failed
    Check -->|通过或仅有玩法建议| Cover["生成开场封面或使用自定义封面"]
    Cover --> Save["上传并读回 · 写入版本和任务终态"]
    Save -->|持久化成功| Ready["succeeded · 可试玩"]
    Save -->|存储或提交失败| Failed
    Check -->|有证据的阻断问题且仍有次数| Retry["最多返工两轮"]
    Retry -->|资源问题且对应节点启用| Assets["重跑对应资源节点"]
    Assets --> Dev
    Retry -->|代码问题或资源节点已跳过| Dev
    Check -->|返工耗尽或试玩环境不可用| Failed
```

1. **输入审核**检查创意、参考图和自定义封面。输入触及红线才进入 `rejected`。模型审核不可用时任务失败。
2. **策划与资源**使用 LangGraph 条件分支。美工选择色板并把参考图传给开发。配乐和音效分别输出程序合成的 WAV，动画节点输出动作与场景过渡指导。明确要求无音乐时跳过配乐，静音跳过配乐与音效，无动画时跳过动画。跳过原因写入 `job_events`。
3. **开发与检验**生成 Canvas 游戏脚本，由受控模板组装玩法页和关卡。Playwright 先打开玩法页，再进入关卡，采集操作前、操作后的关键帧，执行最多 5 个测试按键并记录错误和音频事件。检验节点核对生成内容、可复现的明显故障和创作者明确要求。玩法平衡与证据不足的问题作为建议。阻断问题由对应节点重做并复检，两轮后仍有阻断问题则进入 `failed`。

Pydantic 校验各节点结构化输出。各节点在 `job_events` 保存开始、完成、跳过或失败摘要，前端据此恢复进度。模型调用、角色节点和浏览器试玩均在 Worker 侧执行。[LangGraph 节点实现](../backend/app/agents/workflow.py) · [试玩实现](../backend/app/agents/inspect.py)
