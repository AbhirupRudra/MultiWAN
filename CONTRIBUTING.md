# Contributing to MultiWAN

Thanks for your interest in improving **MultiWAN**!

## Ways to Contribute
- **Report bugs** using the [Bug Report template](https://github.com/AbhirupRudra/MultiWAN/issues/new?template=bug_report.md).
- **Suggest improvements** using the [Feature Request template](https://github.com/AbhirupRudra/MultiWAN/issues/new?template=feature_request.md).
- **Submit Pull Requests** for bug fixes, UI improvements, browser extension enhancements, or documentation updates.

## Developer Setup (Source Mode)
End users do not need Python, but contributors developing from source need Python 3.9+:

```bash
git clone https://github.com/AbhirupRudra/MultiWAN.git
cd MultiWAN
python multiwan_downloader.py --help
```

### Building Standalone Executables Locally
```bash
pip install pyinstaller
python build_executables.py
```
The standalone executable is written to `dist/`.

## Pull Request Checklist
- Keep end-user UX simple and accessible to non-coders.
- Avoid introducing mandatory third-party runtime dependencies for core HTTP/HTTPS downloading.
- Test both standalone mode and browser bridge mode (`--listen`) before submitting.
