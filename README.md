# Blender GPU Render

A RunPod Serverless endpoint that renders Blender 5.3 files with Cycles and returns a video, an image or PNG frames.

## Send a job
```json
{
  "input": {
    "blend_url": "https://example.com/scene.blend",
    "start": 1,
    "end": 120,
    "samples": 128,
    "percent": 100
  }
}
```

| Field | What it does |
| --- | --- |
| `blend_url` | Link to a .blend file, or a .zip with the .blend and its textures |
| `blend_file` | Which .blend in the zip to render, if there are several. Default: the one nearest the top folder |
| `blend_base64` | The file itself, for small files. Use instead of `blend_url` |
| `demo` | `true` renders Blender's default cube, to check that everything works |
| `start`, `end` | Frames to render. Default: the range saved in the file |
| `samples` | Cycles samples. Default: the file's setting |
| `percent` | Size, as a percent of the file's resolution. Default: the file's setting |
| `fps` | Video frame rate. Default: the file's setting |
| `output` | `"video"` (default) or `"frames"` for a zip of PNGs. A single frame always returns a PNG |

## What you get back
`type`, `filename`, `frames`, `device`, `seconds`, `notes`, and either `base64` or `url`. If something goes wrong, the job fails and `error` says why.

Results over 7 MB need an S3-compatible bucket. Set `BUCKET_ENDPOINT_URL`, `BUCKET_ACCESS_KEY_ID` and `BUCKET_SECRET_ACCESS_KEY` on the endpoint. Without a bucket, long videos are compressed more to fit.

## Good to know
- Use `/run` for real renders, and raise the endpoint's execution timeout for long ones. RunPod's default is 10 minutes.
- Everything renders in Cycles. Files made for EEVEE may look different.
- Videos have no sound.
- Scripts saved inside a .blend file do not run automatically, so rigs that need them may not work.
- In Blender, use File > External Data > Pack Resources so textures travel with the file.

Unofficial project, not affiliated with the Blender Foundation. Blender is free software under the GNU GPL: https://www.blender.org
