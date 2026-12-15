FROM ubuntu:24.04
ARG BLENDER_VERSION=5.3.1
ENV DEBIAN_FRONTEND=noninteractive NVIDIA_DRIVER_CAPABILITIES=all PYTHONUNBUFFERED=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl xz-utils ffmpeg python3 python3-pip \
      libx11-6 libxi6 libxxf86vm1 libxfixes3 libxrender1 libxkbcommon0 libsm6 libice6 libgl1 libegl1 \
 && rm -rf /var/lib/apt/lists/* \
 && pip3 install --no-cache-dir --break-system-packages runpod==2.5.0 boto3
# Official Blender build, checked against Blender's published checksum
RUN set -eu; cd /tmp; base="https://download.blender.org/release/Blender${BLENDER_VERSION%.*}"; \
    file="blender-${BLENDER_VERSION}-linux-x64.tar.xz"; \
    curl -fsSLO --retry 3 "$base/$file"; \
    curl -fsSL --retry 3 -o sums "$base/blender-${BLENDER_VERSION}.sha256"; \
    grep " $file\$" sums | sha256sum -c -; \
    mkdir /opt/blender; tar xJf "$file" -C /opt/blender --strip-components=1; rm "$file" sums
WORKDIR /app
COPY handler.py render.py ./
CMD ["python3", "-u", "handler.py"]
