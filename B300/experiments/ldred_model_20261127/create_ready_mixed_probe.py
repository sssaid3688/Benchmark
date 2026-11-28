"""Create a host-only derivative of the never-run mixed-address prototype."""
from pathlib import Path
p = Path(__file__).resolve().parent
s = (p/'ready_single_check.cu').read_text()
s = s.replace('reverse=!strcmp(argv[2],"reverse")', 'reverse=bool(strstr(argv[2],"reverse"))')
start = s.index('  std::vector<unsigned> masks=')
end = s.index('    FILE* raw=', start)
s = s[:start] + '''  // Runtime-only heldouts: nonzero address offsets, both ready parities,
  // and two window lengths. Device function is byte-for-byte unchanged.
  struct Config { unsigned offset,phase; int n,complete; };
  std::vector<Config> configs;
  if(smoke){
    for(unsigned offset:{0u,64u})for(unsigned phase:{0u,1u})for(int complete:{0,1})
      configs.push_back({offset,phase,2,complete});
  }else{
    configs={{0,0,32,1},{64,0,128,1},{0,1,128,0},{64,1,32,0}};
  }
  if(reverse)std::reverse(configs.begin(),configs.end());
  for(auto cfg:configs){
    unsigned mask=1,offset=cfg.offset,phase=cfg.phase;
    int n=cfg.n,complete=cfg.complete,expected_active=complete^int(phase);
    std::string key="m1_n"+std::to_string(n)+"_c"+std::to_string(expected_active)+
      "_o"+std::to_string(offset)+"_p"+std::to_string(phase);
''' + s[end:]
s = s.replace('flags,clocks,n,mask,complete,0,0);','flags,clocks,n,mask,complete,offset,phase);')
s = s.replace('unsigned(complete):~0u','unsigned(expected_active):~0u')
save = '      if(fwrite(out.data(),4,out.size(),raw)!=out.size()||fwrite(times.data(),8,times.size(),raw)!=times.size())return 8;'
assert s.count(save) == 1
s = s.replace(save+'\n','')
s = s.replace('      unsigned long long lo=~0ull,hi=0;', save+'\n      fflush(raw); // Preserve complete raw buffers even if a check fails.\n      unsigned long long lo=~0ull,hi=0;')
s = s.replace('key.c_str(),mask,n,complete,rep,','key.c_str(),mask,n,expected_active,rep,')
dest=p/'ready_mixed_probe.cu';assert not dest.exists();dest.write_text(s)
b=(p/'build_ready_single_check.py').read_text().replace('ready_single_check_source','ready_mixed_source').replace('ready_single_check.cu','ready_mixed_probe.cu').replace('ready_single_check_build','ready_mixed_build')
(p/'build_ready_mixed.py').write_text(b)
print('CREATED mixed host-only driver; not yet compiled or run')
