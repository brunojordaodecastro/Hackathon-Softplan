# Inicia o neo4j (console) e o servidor de embeddings do llama.cpp na porta 8084.
$Dep = $PSScriptRoot
$m = (Get-Content "$Dep\models.json" -Raw | ConvertFrom-Json).models[0]
Start-Process "$Dep\neo4j\bin\neo4j.bat" -ArgumentList 'console'
& "$Dep\llama.cpp\llama-server.exe" -m "$Dep\models\$($m.arquivo)" --embedding --host 127.0.0.1 --port 8084
