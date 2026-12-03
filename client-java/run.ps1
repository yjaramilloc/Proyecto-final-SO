param(
    [string]$Host_ = '127.0.0.1',
    [int]$Port = 9000
)

# "Host" es una variable reservada en PowerShell, por eso Host_.
& java '-Dfile.encoding=UTF-8' -cp "$PSScriptRoot\out" BankClient $Host_ $Port
