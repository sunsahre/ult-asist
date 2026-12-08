# EsliBot Windows Kurulum (Installer) Rehberi

## 1. Uygulama ve Kurulum Dosyasını Oluşturma

Proje kök dizininde (`eslibot\`) aşağıdaki komutu çalıştırın:

```powershell
.\build.bat
```

Bu komut varsayılan olarak:
1. PyInstaller ile ticari `--onedir --windowed` derlemesini yapar ve `dist\EsliBot\EsliBot.exe` çıktısını üretir.
2. Sistemde Inno Setup 6 (`ISCC.exe`) kuruluysa `installer\eslibot.iss` dosyasını derleyerek `installer\output\EsliBot-Setup.exe` tek tık kurulum paketini oluşturur.

Taşınabilir tek dosya (`--onefile`) sürümü için:

```powershell
.\build.bat --onefile
```

> Not: `--onefile` modunda yalnızca `dist\EsliBot.exe` üretilir, kurulum paketi derlenmez.

## 2. Inno Setup 6 Kurulumu (`ISCC.exe` Eksikse)

`build.bat` çıktısında `ISCC.exe` bulunamadı uyarısı alırsanız:

1. Resmi adresten **Inno Setup 6** sürümünü indirin ve kurun:  
   https://jrsoftware.org/isdl.php
2. Kurulum sonrası `.\build.bat` komutunu tekrar çalıştırın veya yalnızca kurulum dosyasını derlemek için şu komutu kullanın:

```powershell
ISCC.exe installer\eslibot.iss
```

## 3. Ticari Dağıtım İpuçları

- **Windows SmartScreen ve Kod İmzalama (Code Signing):** İmzalanmamış `.exe` kurulum dosyaları ilk indirmede Windows SmartScreen uyarısı gösterebilir. Ticari dağıtım öncesinde hem `dist\EsliBot\EsliBot.exe` hem de `installer\output\EsliBot-Setup.exe` dosyalarını geçerli bir **Code Signing / EV Code Signing** sertifikasıyla (`signtool.exe`) imzalamanız önerilir.
- **Kullanıcı Verileri ve Ayarların Korunması:** EsliBot yapılandırma ve kullanıcı verileri `%APPDATA%\EsliBot` dizininde saklanır. `eslibot.iss` kurulum ve güncelleme sırasında bu klasöre dokunmaz; böylece kullanıcı ayarları sürümler arası korunur.
- **Yönetici İzni Gerektirmeden Kurulum:** Kurulum paketi `PrivilegesRequired=lowest` ve `PrivilegesRequiredOverridesAllowed=dialog` ile yapılandırılmıştır; standart kullanıcılar UAC onayı olmadan kurabilir veya isterlerse tüm kullanıcılar için yönetici olarak yükleyebilir.
