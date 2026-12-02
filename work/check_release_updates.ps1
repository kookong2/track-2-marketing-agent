param([Parameter(Mandatory)][string] $AppPath)
$ErrorActionPreference = 'Stop'
$app = [Reflection.Assembly]::LoadFrom((Resolve-Path -LiteralPath $AppPath).Path)
$updater = $app.GetType('Track2MarketingAgent.ReleaseUpdate', $true)
$flags = [Reflection.BindingFlags]'Static, NonPublic'
$select = $updater.GetMethod('Select', $flags)
$root = 'https://github.com/kookong2/track-2-marketing-agent/releases/download'
$digest = 'sha256:' + ('a' * 64)

function New-ReleaseFixture($Version, $Digest = $digest, $Draft = $false, $Url = $null) {
    $name = "Track2MarketingAgent-$Version-win-x64.msi"
    if (-not $Url) { $Url = "$root/v$Version/$name" }
    @{
        tag_name = "v$Version"
        draft = $Draft
        prerelease = $true
        assets = @(@{ name = $name; state = 'uploaded'; browser_download_url = $Url; digest = $Digest; size = 50000 })
    }
}

$releases = @(
    (New-ReleaseFixture '0.1.4')
    (New-ReleaseFixture '0.1.10')
    (New-ReleaseFixture '0.1.9')
    (New-ReleaseFixture '0.1.11' -Digest 'sha256:bad')
    (New-ReleaseFixture '0.1.12' -Draft $true)
    (New-ReleaseFixture '0.1.13' -Url 'https://example.org/setup.msi')
)
$json = [string](ConvertTo-Json -InputObject $releases -Depth 6 -Compress)
$result = $select.Invoke($null, [object[]]@($json.ToString(), [version]'0.1.4'))
if ($null -eq $result -or $result.Version -ne [version]'0.1.10') { throw 'Wrong update release selected.' }
if ($null -ne $select.Invoke($null, [object[]]@($json.ToString(), [version]'0.1.10'))) { throw 'An installed version was offered again.' }

$verify = $updater.GetMethod('MatchesInstaller', $flags)
$fixture = New-TemporaryFile
try {
    [IO.File]::WriteAllBytes($fixture.FullName, [byte[]](1, 2, 3))
    $sha = (Get-FileHash -LiteralPath $fixture.FullName -Algorithm SHA256).Hash
    if (-not $verify.Invoke($null, @($fixture.FullName, [int]3, $sha))) { throw 'A valid installer digest was rejected.' }
    if ($verify.Invoke($null, @($fixture.FullName, [int]2, $sha))) { throw 'A different installer size was accepted.' }
    [IO.File]::WriteAllBytes($fixture.FullName, [byte[]](3, 2, 1))
    if ($verify.Invoke($null, @($fixture.FullName, [int]3, $sha))) { throw 'An altered installer was accepted.' }
} finally {
    Remove-Item -LiteralPath $fixture.FullName
}

'PASS: latest valid GitHub release, no downgrade, and installer integrity'
