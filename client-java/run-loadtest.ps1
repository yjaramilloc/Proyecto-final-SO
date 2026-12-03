param(
    [string]$Host_ = '127.0.0.1',
    [int]$Port = 9000,
    [int]$Count = 50,
    [ValidateSet('BALANCE', 'DEPOSIT', 'WITHDRAW')]
    [string]$Operation = 'BALANCE',
    [string]$Amount = '1.00'
)

$arguments = @($Host_, $Port, $Count, $Operation)
if ($Operation -ne 'BALANCE') {
    $arguments += $Amount
}

& java '-Dfile.encoding=UTF-8' -cp "$PSScriptRoot\out" LoadTest @arguments
