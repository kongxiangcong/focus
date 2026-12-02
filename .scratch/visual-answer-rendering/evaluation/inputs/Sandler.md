# MobileNetV2: Inverted Residuals and Linear Bottlenecks

Table 4 (selected rows and column). ImageNet classification inference using TF-Lite on one large core of Google Pixel 1.
Reported unit: ms.

| Network | CPU |
| --- | --- |
| MobileNetV1 | 113ms |
| MobileNetV2 | 75ms |

Method excerpt (PDF page 4):

initial fully convolution layer with 32 filters, followed by 19 residual bottleneck layers
