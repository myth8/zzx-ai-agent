# RAG 多格式导入测试样例

用于在管理员 RAG 知识库页面手动导入验证。

| 文件 | 类型 | 预期解析结果 |
|---|---|---|
| `01-markdown-guide.md` | Markdown | `source_type=markdown`，3 个切片 |
| `02-pdf-guide.pdf` | PDF | `source_type=pdf`，文本提取，按字符切分 |
| `03-word-guide.docx` | Word | `source_type=docx`，标题和表格转 Markdown，3 个切片 |
| `04-excel-guide.xlsx` | Excel | `source_type=xlsx`，每个 Sheet 转 Markdown 章节，2 个切片 |

导入后预期：

- 列表出现 `MD / PDF / DOC / XLS` 来源标识；
- 文档状态先从 `indexing` 变为 `ready`；
- 前端轮询异步索引任务；
- 索引状态最终为 `UP_TO_DATE`；
- Word 和 Excel 的表格可以在切片详情中看到；
- PDF 第一版只提取文本，不解析图片；
- Markdown 保留原有标题和 Front Matter。

以上数字基于当前解析与切片规则；修改样例内容或切片参数后会变化。
