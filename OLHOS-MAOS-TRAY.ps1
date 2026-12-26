
Add-Type -AssemblyName System.Windows.Forms,System.Drawing
$dir=Split-Path $MyInvocation.MyCommand.Path
$icon=New-Object System.Windows.Forms.NotifyIcon
$icon.Icon=[System.Drawing.SystemIcons]::Application;$icon.Text='Olhos e Maos';$icon.Visible=$true
$menu=New-Object System.Windows.Forms.ContextMenuStrip
function AgentUp{try{$c=New-Object Net.Sockets.TcpClient;$c.Connect('127.0.0.1',18765);$c.Close();$true}catch{$false}}
$start=$menu.Items.Add('Ligar Olhos e Maos');$start.Add_Click({Start-Process pythonw -ArgumentList "`"$dir\olhos_maos.py`" serve" -WorkingDirectory $dir})
$stop=$menu.Items.Add('Desligar Olhos e Maos');$stop.Add_Click({Get-CimInstance Win32_Process -Filter "Name like 'python%'"|Where-Object{$_.CommandLine -like '*olhos_maos.py*'}|ForEach-Object{Stop-Process -Id $_.ProcessId -Force}})
$log=$menu.Items.Add('Ver log');$log.Add_Click({Start-Process notepad "$dir\olhos-maos.log"})
$exit=$menu.Items.Add('Sair do tray');$exit.Add_Click({$icon.Visible=$false;[System.Windows.Forms.Application]::Exit()})
$icon.ContextMenuStrip=$menu
$icon.Add_DoubleClick({if(AgentUp){$icon.ShowBalloonTip(2000,'Olhos e Maos','A correr em 127.0.0.1:18765','Info')}else{$icon.ShowBalloonTip(2000,'Olhos e Maos','Parado','Warning')}})
[System.Windows.Forms.Application]::Run()
