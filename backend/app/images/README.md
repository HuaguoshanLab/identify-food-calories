# 图片安全

[上传校验](service.py)在调用视觉模型前限制字节数和像素，检查 MIME 与实际解码结果，重新编码以去除元数据。处理后的图片由[私有临时存储](repository.py)管理，支持主动删除和过期清理。

上游只获得经过运行时校验的 `ValidatedImageReference`。此模块可依赖 Pillow、核心配置和标准库，不依赖 Web 框架、数据库、Agent 图或模型 SDK。禁止记录或持久化原图、Base64、EXIF、文件名或公开 URL。

[图片识别与追问](../../../docs/learning/feature-image-analysis.md) · [视觉模型接口](../providers/vision/README.md)
