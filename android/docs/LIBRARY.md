# Android 本机学习库

材料导入后会复制到应用私有目录 `noBackupFilesDir/library`，不再依赖文件选择器的读取权限。卸载前请先导出备份。**备份是明文 ZIP**，包含课程、个人学习记录和材料原件；照片原件可能带有拍摄位置。预览和发给模型的图片经系统解码、校正方向并重新编码为 JPEG，不复制原图的 EXIF。

## 接入约定

整个应用共用一个 `Library` 实例，在工作线程调用。页码从 1 开始。第一次 `load()` 返回 `data: null`，先用 `save()` 保存初始状态再导出。状态为 `{version:1, courses:[], profile:{}, prefs:{}, ...}`，其他字段原样保留。凭据和服务配置由网络层单独管理，不要写入学习状态。

1. `inspect(uri)` 在私有目录检查并暂存选中的备份，返回 `data`、`materials`、版本、材料数 `count` 和原件总字节数 `bytes`。检查时需同时容纳 ZIP 和解包后的文件。
2. 调用方校验课程内容与引用，告知用户这是**整库替换**，确认期间暂停编辑。取消或校验失败时调用 `cancelRestore()`。
3. 仅在确认后调用 `restore(uri)`，传入同一 URI。它使用已检查的私有副本，不重读外部文件。新库就绪后才原子切换目录指针；切换前失败仍使用旧库。恢复成功后返回新的 `load()` 结果。进程重启后需重新检查。

## 材料与容量

| 类型 | 单份上限 | 读取方式 |
| --- | ---: | --- |
| PDF | 128 MiB | [PDFBox Android 2.0.27.0](https://github.com/TomRoush/PdfBox-Android) 按页取文字，缓存一个文档和四页文字；[PdfRenderer](https://developer.android.com/reference/android/graphics/pdf/PdfRenderer) 负责页图。扫描页可能没有文字，不做本机 OCR。 |
| JPEG、PNG、WebP | 32 MiB | [ImageDecoder](https://developer.android.com/reference/android/graphics/ImageDecoder) 限制解码尺寸。照片及 PDF 页图的 JPEG 长边最多 1800 像素。 |
| TXT、MD | 4 MiB | 支持 UTF-8、带 BOM 的 UTF-16 和 GB18030，约每 6000 个 UTF-16 单元分页，尽量在换行处分隔。 |

材料总量上限 1 GiB、1000 份；学习状态上限 16 MiB。ZIP 只接受 `data.json`、`manifest.json` 和清单中的 `materials/<UUID>`，逐项核对解压大小、CRC、页数与格式。只从可信来源恢复备份。
