# 社区大字印房

社区阅览点把读物定稿交给印房。排版员录入稿件与版心，预览某个修订后冻结，再改稿时可另冻新版。值班员按冻结版页打样，用样纸号领纸并登记检查标记。正式印单固定原版页并要求实际出纸。交接员凭原单和正式纸号签交，阅览点在服务重开后也能凭原单号回查首执。

## 运行

需要 Python 3.11 标准库。在项目根目录运行。

```sh
python3 -B check_project.py
python3 -B -m examples.shift
python3 -B -m handover.http_api --data-dir ./shift-data --port 8080
```

`check_project.py` 由运行控制台提供，执行 `tests` 下的完整 unittest 回归。也可直接运行 `python3 -B -m unittest discover -s tests -t . -v`。演示从 `examples/shift.json` 读取班次，在独立临时目录运行真实 HTTP 服务，现场取样后签交，并重新打开原数据核对首执。服务默认监听 `127.0.0.1`，用 `office.sqlite3` 存草稿、版本、印单和首执，用 `press.sqlite3` 存设备队列、实出、纸位及领样。每次打开补齐缺失表或索引，保留已有数据。示例只由演示入口显式写入；服务初始化不会覆盖用户改稿。

## 排版与纸件

版心用正整数格宽和每页行数设定。CRLF 或 CR 归一为 LF，制表符转一格空白，每个 Unicode 码点占一格，各逻辑行按格宽单独折行，空行保留一个行位。按每页行数分组，过滤全空白页组，再从 1 给余下页组编号。页文由行位以 LF 连接，摘要为该页文 UTF-8 字节的 SHA-256。样例在 3 格、每页 2 行时得到「甲乙丙／丁戊己」「庚辛壬／癸」「子丑寅／卯」三页。冻结版保存逐页文本与摘要，打样和正式下印都读取指定冻结页。版面相同的纸可以多次实出，每张纸都有自己的设备纸号。

压机有 `main` 和 `aux` 两个托盘。正式纸走 `main`，样张托盘可用 `--sample-tray` 指定，默认同盘。现场能按托盘盘点纸号、纸位和可选边签。领样按实纸号处理，离盘后走纸仍留账。正式交件时裁掉印边，保留原走纸和交件记录。

## JSON HTTP

POST 和 PUT 的请求体为 JSON 对象，使用 `Content-Type: application/json`。标识符由至多 64 个 ASCII 字母、数字、下划线、点或连字符组成，首字符为字母或数字。版页字段使用 1 起算的整数页号。下表中的路径参数用实际值替换。

| 方法与路径 | 输入与结果 |
| --- | --- |
| `PUT /drafts/{draft_id}` | `text`、`width`、`lines_per_page`。保存并返回新修订（201）。 |
| `GET /drafts/{draft_id}` | 读当前稿件修订。 |
| `GET /drafts/{draft_id}/revisions/{revision}/preview` | 预览固定修订，返回行序、页文和摘要。 |
| `POST /editions` | `draft_id`、`revision`。冻结指定修订的校样，返回版号、页序、页文和摘要（201）。 |
| `GET /editions/{edition_id}` | 读完整冻结版。 |
| `POST /samples` | `request_id`、`edition_id`、`page_number`。返回实际样纸号和 `waiting`。同请求同参读原纸和当前状态，另一个请求号可打同版。 |
| `GET /samples/waiting` | 按登记顺序列出尚未领取的样张。 |
| `POST /samples/{paper_id}/pickup` | `mark` 为非空白文本。返回实领纸号、版页和原标记。重领同纸返回原标记。 |
| `POST /orders` | `order_id`、`edition_id`、`page_number`。受理或续办。`printed` 附实际纸号，`pending` 表示待核。 |
| `GET /orders/{order_id}` | 只读正式单。`active` 为在办，`pending` 为待核，`retryable` 为旧次已结清可补印，`printed` 为实出可交。 |
| `POST /orders/{order_id}/deliver` | `paper_id`。用已核实的本单正式纸签交，返回 `receipt_id`、原版页和纸号。 |
| `GET /orders/{order_id}/receipt` | 按原号回查签存结果。 |
| `POST /withdrawals` | `withdrawal_id`、`draft_id`。受理待办返回 202，撤成返回 200，回执含两项原参和 `state`。 |
| `GET /withdrawals/{withdrawal_id}` | 按号查回执及状态码，不推进撤稿。 |

返回错误对象含 `error` 和 `message`。非法版心或请求格式报 400，全空白校样报 422。缺稿、缺版、缺页、未知正式单和未签交首执报 404。已经受理的同号换版或换页、另一正式单仍待核、按样张入口取正式纸或用错误实纸签交均报 409。缺版、缺页或换参不会新增走纸。样纸和异单纸不能签作正式纸。

印务派印上下文和设备实出各自提交。失答后查询或尝试交件不会驱动设备，样张仍可打印和领取。使用原单号与原版页续办时，原次仍未结清则待核。确认原次实出就返回原纸号；确认原次未出并失去走纸资格后才补印。补印完成后重投旧动作不会再出纸。签交后的同件重试返回原执，不再走纸。

## 本机班次夹具与回归

用 `build_server` 的 `fixture=True` 开启本机夹具。`reply_faults={'J': 'before'}` 在原动作已排队、尚未走纸时截断一次设备回报，`'after'` 在设备实出后截断一次设备回报。HTTP 仍返回印务服务的待核状态。`GET /_press` 返回设备动作、实出和双托盘盘点。`POST /_press/actions/{action_id}/retire` 接受 `{}`，结清仍排队的动作。`POST /_press/actions/{action_id}/advance` 接受 `{}`，模拟推进或迟到重投。回归可重开同一存储目录，夹具命令不会替代印务续办。常规服务不暴露这些端口。

完整回归覆盖字符格和冻结页源、空稿与非法版心、缺页不上机、混盘实出和按号取样、同号换版换页、走纸前后失答、待核期间领样、终局补印及迟到重投、错误交件、首执重领和重开初始化。可单独运行两种失答场景。

```sh
python3 -B -m unittest -v tests.test_run.TestRun.test_loss_after_impression tests.test_run.TestRun.test_loss_before_impression
```
