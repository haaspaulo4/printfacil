"""
notification.py - Notificações nativas do Windows para o PrintFácil.

Usa PowerShell para exibir notificações de Toast nativas do Windows 10/11
sem necessitar de dependências externas (como win10toast ou plyer).
"""

import subprocess
import loguru

logger = loguru.logger.bind(name="notification")


def show_toast(title: str, message: str, app_id: str = "PrintFácil") -> bool:
    """
    Exibe uma notificação Toast nativa no Windows 10/11 via PowerShell.
    Retorna True se enviada com sucesso, False caso contrário.
    """
    # Escapa aspas simples nas strings para evitar quebra de sintaxe no PowerShell
    escaped_title = title.replace("'", "''")
    escaped_message = message.replace("'", "''")
    escaped_app_id = app_id.replace("'", "''")

    # Script PowerShell para exibir Toast Notification nativo usando a API do Windows Runtime (WinRT)
    ps_script = (
        f"[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]; "
        f"$template = [Windows.UI.Notifications.ToastTemplateType]::ToastText02; "
        f"$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent($template); "
        f"$textNodes = $xml.GetElementsByTagName('text'); "
        f"[void]$textNodes.Item(0).AppendChild($xml.CreateTextNode('{escaped_title}')); "
        f"[void]$textNodes.Item(1).AppendChild($xml.CreateTextNode('{escaped_message}')); "
        f"$toast = New-Object Windows.UI.Notifications.ToastNotification $xml; "
        f"[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{escaped_app_id}').Show($toast)"
    )

    try:
        # Executa em background para não travar a UI
        subprocess.Popen(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
        )
        logger.info(f"Notificação enviada: [{title}] {message}")
        return True
    except Exception as e:
        logger.error(f"Erro ao enviar notificação toast via PowerShell: {e}")
        return False
