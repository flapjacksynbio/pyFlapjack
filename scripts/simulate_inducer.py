import numpy as np
import flapjack
from flapjack import Flapjack
import sys

def step(p, signal, growth_rate, dt):
    '''
    Update protein levels p according to signal
    '''
    dpdt = growth_rate * signal**2 / (1 + signal**2) - growth_rate * p
    return p + dpdt*dt

def main(argv):
    if len(argv)<3:
        print('''
        Usage:
            python simulate_inducer.py "<Assay name>" "<Description>"
        ''')
        return
    assay_name = argv[1]
    assay_description = argv[2]

    fj = Flapjack.from_env()

    # Create a new study or re-use existing study
    study_name = 'Inducible promoter simulation'
    study = fj.get('study', name=study_name, is_owner=True)
    if len(study)==0:
        study = fj.create('study', 
                            name=study_name, public=False,
                            description='Simulation of inducible gene expression'
                            )

    # Add a new assay
    assay = fj.create('assay', 
                        name=assay_name,
                        description=assay_description,
                        machine='Simulator',
                        temperature=37,
                        study=study.id[0]
                        )

    # Get or create a media and strain
    media = fj.get('media', name='Simulated media')
    if len(media)==0:
        media = fj.create('media', name='Simulated media', description='Gompertz growth model')
    strain = fj.get('strain', name='Simulated strain')
    if len(strain)==0:
        strain = fj.create('strain', name='Simulated strain', description='Gompertz growth model')

    # Get or create the DNA and vector
    dna = fj.get('dna', name='pSIM1')
    if len(dna)==0:
        dna = fj.create('dna', name='pSIM1')
    vector = fj.get('vector', name='pSIM1')
    if len(vector)==0:
        vector = fj.create('vector', name='pSIM1', dnas=[dna.id[0]])

    # Get or create the chemical and supplement
    chemical = fj.get('chemical', name='A')
    if len(chemical)==0:
        chemical = fj.create('chemical', name='A', description='Simulated inducer')

    # Get or create the signals
    signal = fj.get('signal', name='SFP')
    if len(signal)==0:
        signal = fj.create('signal', name='SFP', color='green', description='Simulated fluorescent protein')
    od = fj.get('signal', name='SOD')
    if len(od)==0:
        od = fj.create('signal', name='SOD', color='black', description='Simulated OD')

    # Create the samples
    for i in range(12):
        # Inducer concentration
        conc = 10**(i/2-3)
        # See if a supplement already exists
        supplement = fj.get('supplement', chemical=chemical.id[0], concentration=conc)
        if len(supplement)==0:
            supp_name = chemical.name[0] + f' {conc}'
            supplement = fj.create('supplement', name=supp_name, chemical=chemical.id[0], concentration=conc)
        # Create a new sample
        sample = fj.create('sample',
                        row=1, col=i,
                        media=media.id[0],
                        strain=[strain.id[0]],
                        vector=vector.id[0],
                        assay=assay.id[0],
                        )
        fj.patch('sample', sample.id[0], supplements=[supplement.id[0]])
        # Create the measurements for this sample
        dt = 24/100
        p = 0
        series = [[] for _ in range(2)]
        for t in range(100):
            growth_rate = flapjack.gompertz_growth_rate(t*dt, 0.01, 1, 1, 4)
            odval = flapjack.gompertz(t*dt, 0.01, 1, 1, 4)
            series[0].append(p * odval)
            series[1].append(odval)
            p = step(p, conc, growth_rate, dt)
        for channel, values in zip([signal, od], series):
            fj.upload_measurements({"Time": np.arange(100) * dt, "Measurement": values},
                                   sample=sample.id[0], signal=channel.id[0])
        
if __name__=='__main__':
    main(sys.argv)