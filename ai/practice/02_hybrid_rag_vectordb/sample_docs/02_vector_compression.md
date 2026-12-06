# 벡터 인덱스 압축과 최적화 노트

## 1. Scalar Quantization과 Binary Quantization

원본 Float32 벡터는 차원당 4바이트를 차지해 문서가 많아지면 RAM 부담이 커진다.
Scalar Quantization(Int8)은 각 차원을 1바이트 정수로 압축해 메모리를 4배 줄이면서도 98~99% 수준의 검색 정확도를 유지한다.

Binary Quantization(1-bit)은 부호에 따라 1비트로 압축해 메모리를 32배 줄이고 CPU 비트 연산(XOR, POPCNT)으로 해밍 거리를 초고속 계산한다.
다만 Binary Quantization은 단독으로 쓰면 양자화 오차 때문에 순위가 뒤바뀔 수 있으므로 주의가 필요하다.

## 2. MRL과 Oversampling & Rescoring

MRL(Matryoshka Representation Learning) 지원 임베딩 모델은 앞쪽 차원에 핵심 의미가 집중되어 있어
앞쪽 256~1024차원만 잘라내고 L2 재정규화해도 의미를 잘 보존한다.
예를 들어 3072차원을 1024차원으로 줄이고(3배) Binary 양자화(32배)를 결합하면 최대 96배까지 압축할 수 있다.

압축으로 잃은 정확도를 보완하는 핵심 패턴이 Oversampling & Rescoring이다.
RAM의 압축 인덱스에서 목표 Top-K의 4~10배 후보를 먼저 초고속으로 뽑은 뒤(Oversampling),
디스크에 보관해 둔 해당 후보들의 원본 Float32 벡터만 읽어와 정밀 코사인 유사도를 다시 계산한다(Rescoring).
